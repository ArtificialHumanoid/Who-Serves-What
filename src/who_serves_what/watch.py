"""Look for what the bundled comparisons lack: newer versions, models, and scores."""

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from contextlib import nullcontext
from copy import deepcopy
from datetime import timedelta
from fractions import Fraction
from urllib.parse import quote

from . import benchmarks, published_tables, rankings, rates, refresh
from ._sources import CollectionError, capturing, read, saved_responses, utc_now

__all__ = ["run", "summary"]

_STORE = "https://huggingface.co/datasets/evaleval/EEE_datastore/"
_API = "https://huggingface.co/api/datasets/evaleval/EEE_datastore/"
_FORMAT = 1
_PAGE = 1000
# The store rebuilds these copies of its records after each upload.
_COPY = re.compile(
    "cron: flat rebuild .*|Update viewer parquets and dataset card configs"
)
_LISTED = re.compile(
    r"[A-Z] (?:\d+|-)\t:\d{6} \d{6} [0-9a-f]{40}\.{3} ([0-9a-f]{40})\.{3} "
    r"([A-Z])\d*\t(.+)"
)
_BLOB = re.compile(r"(?m)^index 0{40}\.\.([0-9a-f]{40})$")
_PATH = re.compile(r"(?m)^\+\+\+ b/(.+?)\t?$")
# How many records a run reads on their own. An edit of the store can touch
# thousands of records at once, and most of what they state was listed before.
_MOST_ALONE = 500
# The time to compare a name grows with the square of its length. The longest one
# that a source gave in a week had 136 characters.
_LONGEST_NAME = 300

# What sources call a bundled benchmark, if that is not only its own name. The
# bundled Code Migration scores belong to the subset in the Vals Index, and Vals
# gives the whole benchmark the bare name.
_ALIASES = {
    "AA Coding Agent Index": (
        "AA Coding Agent Index",
        "Artificial Analysis Coding Agent Index",
        "Coding Agent Index",
    ),
    "AA Intelligence Index": (
        "AA Intelligence Index",
        "Artificial Analysis Intelligence Index",
        "AA Index",
    ),
    "Code Migration": ("Vals Index - Code Migration",),
}
# The evaluator of a benchmark whose bundled scores were quoted by another page.
_EVALUATORS = {"Code Migration": "vals-ai"}
_SCALES = {"percent": 1, "points": 1, "proportion": 100}
# A table states its scores to one decimal place.
_ROUNDING = Fraction(1, 20)
# A plus or a percent sign can give a name or a number another meaning.
_VERSIONED = re.compile(
    r"(?![^+%]*[+%])(.+?)[\W_]*v?([0-9]+(?:\.[0-9]+)*)(?:[\W_]*overall)?[\W_]*",
    re.IGNORECASE,
)
_AA_INDEX = "artificial_analysis.artificial_analysis_intelligence_index"
_EFFORT = (
    "(?:(?:non-)?reasoning|thinking|adaptive|default fallback|with fallbacks|none"
    "|(?:minimal|low|medium|high|xhigh|max|ultra)(?: effort| reasoning)?)"
)
_SETTINGS = re.compile(rf"\s*\({_EFFORT}(?:,\s*{_EFFORT})*\)\s*$", re.IGNORECASE)
# What a record in another form can raise.
_DAMAGED = (
    ArithmeticError,
    AttributeError,
    KeyError,
    RecursionError,
    TypeError,
    ValueError,
)


def _slug(text):
    """Even out the case and the punctuation in which sources write a name."""
    return re.sub(r"[\W_]+", "-", text.lower()).strip("-")


def _joined(text):
    """Write a name without its case and its punctuation."""
    return _slug(text).replace("-", "")


def _whole(name):
    """
    Refuse a name that is too long, and write a question mark for half a character.

    A source can cut a name in the middle of a character pair.
    """
    name = name.encode("utf-8", "replace").decode("utf-8")
    if len(name) > _LONGEST_NAME:
        raise ValueError("The name is too long to compare")
    return name


def _order(version):
    """Compare versions by their numbers. A date has none, so it comes first."""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        return ()
    return tuple(map(int, re.sub(r"(?:\.0+)+$", "", version).split(".")))


def _model_key(name):
    """
    Reduce the name of a model to a form that its other spellings share.

    The effort that a source adds in brackets is dropped. A size or a date stays,
    because it tells two models apart.
    """
    name = _SETTINGS.sub("", name).replace("+", " plus ")
    return re.sub("(?<=[a-z])-(?=[0-9])", "", _slug(name))


def _bundled_keys(name):
    """Reduce the name of a bundled model, which can start with its lab and a slash."""
    return {_model_key(name), _model_key(name.rpartition("/")[2])}


def _fetch(address, pause):
    """Read one address of the store, and try again after a failure."""
    # The store counts the requests of an address over five minutes.
    for wait in (pause, 30 * pause, 300 * pause):
        time.sleep(wait)
        try:
            return read(address)
        except CollectionError as error:
            failure = error
    raise failure


def _commits(newest, page, pause):
    """Return one page of the store's history, newest first."""
    listing = _fetch(f"{_API}commits/{newest}?limit={_PAGE}&p={page}", pause)
    try:
        return [
            {name: commit[name] for name in ("id", "title", "date")}
            for commit in json.loads(listing)
        ]
    except (KeyError, TypeError, ValueError):
        raise CollectionError("The store lists its history in another form") from None


def _window(read_to, since, pause):
    """
    List the commits after the last one read, oldest first.

    # Returns
    - The commits, and the id of the one before them. Without `read_to`, or
      when the history no longer holds it, that is the last commit before `since`.
    """
    commits, newest, page = [], "main", 0
    while batch := _commits(newest, page, pause):
        if commits and batch[0]["id"] == newest:
            raise CollectionError("The store repeats a page of its history")
        for commit in batch:
            if commit["id"] == read_to if read_to else commit["date"] < since:
                return commits[::-1], commit["id"]
            commits.append(commit)
        newest, page = commits[0]["id"], page + 1
    if not commits:
        raise CollectionError("The store lists no history")
    if read_to:
        # The saved commit disappeared. Fall back within the same history
        # so a new upload cannot change the window between two requests.
        for n, commit in enumerate(commits):
            if commit["date"] < since:
                return commits[:n][::-1], commit["id"]
    return commits[:-1][::-1], commits[-1]["id"]


def _is_record(path):
    return path.startswith("data/") and path.endswith(".json")


def _listing(start, end, pause, new=False):
    """
    Map each record that a window added or changed to its Git blob.

    With `new`, only the records that it added count.
    """
    records = {}
    listing = _fetch(f"{_API}compare/{start}..{end}?raw=true", pause)
    *lines, rest = listing.split("\n")
    if rest:
        raise CollectionError("The store cut its list of changes")
    for line in lines:
        listed = _LISTED.fullmatch(line)
        if listed is None:
            raise CollectionError("The store lists its changes in another form")
        blob, status, path = listed.groups()
        if _is_record(path) and (status == "A" if new else status != "D"):
            records[path] = blob
    return records


def _blob(text):
    content = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0%s" % (len(content), content)).hexdigest()


def _added(diff):
    """Yield the path, the blob, and the text of each new file that a diff holds."""
    for part in re.split("(?m)^diff --git ", diff)[1:]:
        head, _, body = part.partition("\n@@ ")
        path, blob = _PATH.search(head), _BLOB.search(head)
        # The rest of the line with the @@ mark comes first.
        lines = body.split("\n")[1:-1]
        if not (path and blob and lines):
            continue
        end = "\n"
        if lines[-1].startswith("\\"):
            # Git marks a file whose last line has no line feed.
            lines, end = lines[:-1], ""
        text = "\n".join(line[1:] for line in lines) + end
        if _blob(text) == blob[1]:
            yield path[1], blob[1], text


def _alone(commit, records, pause):
    """Read records one by one, as they were at a commit."""
    for path, blob in records:
        text = _fetch(f"{_STORE}raw/{commit['id']}/{quote(path)}", pause)
        if _blob(text) != blob:
            raise CollectionError("A record differs from the list of changes")
        yield path, blob, text


def _records(commits, start, pause):
    """
    Yield each record that the commits added or changed, with its commit.

    The uploads hold most records in bulk. Each new one counts as its upload shows
    it, because a later commit can change or delete it. The new records of an
    upload that cannot be fetched are read one by one, as they were then.

    The list of changes names the records that the store holds in the end. One that
    no upload shows in that state, such as an edited or a moved one, is read on its
    own. Its commit has no date, because nothing tells when its source uploaded it.
    A record beyond the limit comes without its text.
    """
    listed, left = _listing(start, commits[-1]["id"], pause), _MOST_ALONE
    for before, commit in zip([start, *(c["id"] for c in commits)], commits):
        if _COPY.fullmatch(commit["title"]):
            continue
        try:
            diff = _fetch(f"{_API}compare/{before}..{commit['id']}", pause)
            if not (diff.startswith("diff --git ") and diff.endswith("\n")):
                raise CollectionError("The store shows an upload in another form")
            shown = _added(diff)
        except CollectionError:
            new = _listing(before, commit["id"], pause, new=True)
            left -= len(new)
            if left < 0:
                raise
            shown = _alone(commit, new.items(), pause)
        for path, blob, text in shown:
            if _is_record(path):
                if listed.get(path) == blob:
                    del listed[path]
                yield commit, path, text
    end, rest = {**commits[-1], "date": None}, [*listed.items()]
    for path, _, text in _alone(end, rest[:left], pause):
        yield end, path, text
    for path, _ in rest[left:]:
        yield end, path, None


def _bundled():
    """Group the results that this package ships by benchmark and version."""
    found = defaultdict(list)
    for evaluation in (*rankings.PUBLISHED, *rates.PUBLISHED):
        found[evaluation.benchmark, evaluation.version] += evaluation.results
    return found


class _Names:
    """The names under which a source can list one of these benchmarks."""

    def __init__(self, benchmarks):
        self.exact = {
            _joined(name): benchmark
            for benchmark in benchmarks
            for name in _ALIASES.get(benchmark, (benchmark,))
        }
        # A name that holds one of these can be another spelling. The first two
        # words of a name tell it from others, and AA adds its own to any name.
        self.parts = {*self.exact} | {
            "".join([word for word in _slug(name).split("-") if word != "aa"][:2])
            for name in benchmarks
        }

    def versioned(self, record, result):
        """Return the benchmark and the version that a result states."""
        name = result["source_data"]["dataset_name"]
        index = (
            result["evaluation_name"] == _AA_INDEX
            and "AA Intelligence Index" in self.exact.values()
        )
        if index:
            # AA states the version once for the whole record.
            details = record["source_metadata"]["additional_details"]
            name = f"AA Intelligence Index {details['api_intelligence_index_version']}"
        stated = _VERSIONED.fullmatch(_whole(name))
        benchmark = self.exact.get(_joined(stated[1])) if stated else None
        if index and not benchmark:
            raise ValueError("The record states no version of the index")
        return benchmark, stated[2] if benchmark else None

    def similar(self, result):
        """Return the name of a result that looks like one of the benchmarks."""
        for name in (result["source_data"]["dataset_name"], result["evaluation_name"]):
            # A name such as source.category.benchmark starts with other words. One
            # such as benchmark.v2 or benchmark.v2.hard does not.
            joined = _joined(re.sub(r"^((?![vV]?\d)\w+\.)+(?![vV]?\d)", "", name))
            if any(part in joined for part in self.parts):
                return _whole(name)
        return None


def _agrees(score, result):
    """Tell whether a result states a bundled score, apart from the rounding."""
    unit = result["metric_config"]["metric_unit"]
    if unit not in _SCALES:
        raise ValueError("The score has an unknown unit")
    # As text, true is no number. A float bounds the size of a number.
    given = str(result["score_details"]["score"])
    stated = Fraction(str(float(given))) * _SCALES[unit]
    return abs(stated - score) <= _ROUNDING


def _kind(error):
    """Name an error, and a missing field. Another message could quote a score."""
    return repr(error) if isinstance(error, KeyError) else type(error).__name__


class _Findings:
    """What the records of one run state about the bundled benchmarks."""

    def __init__(self, state, now):
        self.now = now
        self.bundled = _bundled()
        self.benchmarks = _Names({benchmark for benchmark, _ in self.bundled})
        self.newest = defaultdict(tuple)
        for benchmark, version in self.bundled:
            self.newest[benchmark] = max(self.newest[benchmark], _order(version))
        self.versions = [
            entry
            for entry in state["versions"]
            if entry["benchmark"] in self.newest
            and _order(entry["version"]) > self.newest[entry["benchmark"]]
        ]
        self.listed = {(e["benchmark"], _order(e["version"])) for e in self.versions}
        self.known = {name: set(keys) for name, keys in state["models"].items()}
        for (benchmark, version), results in self.bundled.items():
            self.known.setdefault(f"{benchmark} {version}", set()).update(
                *(_bundled_keys(result.model_version) for result in results)
            )
        self.names = set(state["names"])
        self.uploads = dict(state["uploads"])
        self.models, self.related, self.unread = [], [], {}
        self.count, self.edited, self.uploaded, self.results = 0, 0, {}, Counter()
        # For each bundled score and each time at which its evaluator was read,
        # whether each record agrees.
        self.agreed = defaultdict(dict)

    def add(self, commit, path, text):
        """Take what one record states, or count it if it comes without its text."""
        if text is None:
            self.edited += 1
            return
        source = path.split("/")[1]
        place = {
            "source": source,
            "record": f"{_STORE}blob/{commit['id']}/{quote(path)}",
        }
        self.count += 1
        if commit["date"]:
            self.uploaded[source] = commit["date"][:10]
        # The record counts once for each kind of error, in their order.
        results, kinds = [], {}
        try:
            record = json.loads(text)
            results = [*record["evaluation_results"]]
        except _DAMAGED as error:
            kinds[_kind(error)] = None
        for result in results:
            try:
                self._add(record, result, place)
            except _DAMAGED as error:
                kinds[_kind(error)] = None
        for kind in kinds:
            first = {**place, "error": kind, "records": 0}
            self.unread.setdefault((source, kind), first)["records"] += 1

    def _add(self, record, result, place):
        benchmark, version = self.benchmarks.versioned(record, result)
        if benchmark is None:
            name = self.benchmarks.similar(result)
            if name and name not in self.names:
                self.names.add(name)
                self.related.append({"name": name, **place})
            return
        self.results[place["source"]] += 1
        model = _whole(record["model_info"]["name"])
        key = _model_key(model)
        order = _order(version)
        if order > self.newest[benchmark] and (benchmark, order) not in self.listed:
            newer = {"benchmark": benchmark, "version": version}
            self.versions.append({**newer, **place, "listed_at": self.now})
            self.listed.add((benchmark, order))
        for (name, shipped), results in self.bundled.items():
            if name == benchmark and _order(shipped) == order:
                known = self.known[f"{name} {shipped}"]
                if key not in known:
                    compared = {"benchmark": name, "version": shipped}
                    self.models.append({**compared, "model": model, **place})
                known.add(key)
                if _EVALUATORS.get(name) == place["source"]:
                    read_at = float(record["retrieved_timestamp"])
                    # A time in another form could hide what was read later. In
                    # seconds, it has ten digits until the year 2286.
                    if not 1e9 <= read_at < 1e10:
                        raise ValueError("The record gives no time in seconds")
                    for bundled in results:
                        if key in _bundled_keys(bundled.model_version):
                            named = (name, shipped, bundled.model_version)
                            agrees = _agrees(bundled.score, result)
                            said = self.agreed[named].setdefault(read_at, [])
                            said.append((agrees, place))

    def changes(self):
        """List each bundled score that its evaluator did not state when last read."""
        last = {named: said[max(said)] for named, said in self.agreed.items()}
        return [
            {"result": " · ".join(named), **said[-1][1]}
            for named, said in last.items()
            if not any(agrees for agrees, _ in said)
        ]


def _reread(recheck_after, replay):
    """
    Read the published tables again.

    # Returns
    - The results that the tables no longer state as this package ships them, and
      the tables that were unavailable, unreadable, or held for review.
      `fetched` distinguishes a received response from a failed request.
    """
    outcomes = refresh.run(
        refresh.bundled(),
        sources=tuple(published_tables._TABLES),
        recheck_after=recheck_after,
        replay=replay,
    )["report"]["sources"]
    changes, unread = [], []
    for name, outcome in outcomes.items():
        table = published_tables._TABLES[name]
        place = {"source": table.title, "record": table.url}
        if outcome["error"]:
            fetched = not any("error" in page for page in outcome["captures"])
            unread.append({**place, "error": outcome["error"], "fetched": fetched})
        elif outcome["review"]:
            reasons = sorted({item["reason"] for item in outcome["review"]})
            unread.append({**place, "error": ", ".join(reasons), "fetched": True})
        changes += [
            {"result": " · ".join(map(str, row["key"][1:])), **place}
            for kind in refresh._CHANGES
            for row in outcome[kind]
        ]
    return changes, unread


def _discover(catalog, task, state, now, policy, replay):
    """Track sightings separately from accepted scores and from the EEE cursor."""
    task = catalog.task(task)
    if task not in catalog.tasks:
        raise ValueError("Choose a task from the catalog")
    if state is not None and "seen" not in state:
        raise ValueError("Use the discovery state for this catalog")
    if policy is not None and not isinstance(policy, benchmarks.Policy):
        raise ValueError("Supply a benchmarks.Policy")
    seen = {tuple(key) for key in state["seen"]} if state else set()
    failed = {tuple(key) for key in state.get("failed", ())} if state else set()
    tracked = catalog.tasks[task]
    policy = policy or benchmarks.Policy()
    saved = None if replay is None else saved_responses(replay)
    sources, families, versions, notifications = {}, [], [], []
    bodies = {}
    for name, feed in catalog.feeds.items():
        with capturing(saved) as captures:
            try:
                candidates = benchmarks._invoke(feed, benchmarks.Candidate, captures)
            except CollectionError as error:
                candidates = []
                failure = str(error)
                if "failed" in policy.notify and (task, name) not in failed:
                    notifications.append(
                        {
                            "id": refresh._revision((task, name, "failed"))[:16],
                            "source": name,
                            "task": task,
                            "reason": "failed",
                            "error": failure,
                        }
                    )
                failed.add((task, name))
            else:
                failure = None
                failed.discard((task, name))
        sources[name] = {
            "error": failure,
            "captures": [refresh._receipt(c) for c in captures],
        }
        bodies.update((c["sha256"], c["text"]) for c in captures if "text" in c)
        for item in candidates:
            if catalog.task(item.task) != task:
                continue
            suite = catalog.benchmark(item.benchmark)
            if suite not in tracked:
                # Group all editions, including unversioned sightings, by family.
                reason, group, key = "new_family", families, (task, suite)
            elif item.version is not None and item.version not in tracked[suite]:
                reason, group, key = (
                    "new_edition",
                    versions,
                    (task, suite, item.version),
                )
            else:
                continue
            if key in seen:
                continue
            seen.add(key)
            entry = {
                "id": refresh._revision(key)[:16],
                "reason": reason,
                "source": name,
                "task": task,
                "benchmark": suite,
                "version": item.version,
                "url": item.url,
            }
            group.append(entry)
            if reason in policy.notify:
                notifications.append(entry)
    return {
        "state": {
            "seen": [list(key) for key in sorted(seen)],
            "failed": [list(key) for key in sorted(failed)],
        },
        "report": {
            "checked_at": now,
            "task": task,
            "families": families,
            "versions": versions,
            "sources": sources,
            "notifications": notifications,
            "alert": bool(notifications),
        },
        "bodies": bodies,
    }


def run(
    state=None,
    *,
    now=None,
    days=8,
    pause=1,
    recheck_after=60,
    replay=None,
    catalog=None,
    task=None,
    policy=None,
):
    """
    Look for benchmark changes. With a caller catalog, read only its discovery
    feeds for the chosen task. The report separates previously unknown families
    from untracked versions of known benchmarks. Pass the returned state to
    suppress repeated sightings. Use refresh.run to check the tracked scores.

    Without a catalog, check the bundled comparisons as follows.

    Every Eval Ever collects results from many leaderboards as public records.
    A run reads each record that was added or changed since the last run. It then
    reads the published tables of this package again.

    Nothing is written, and no score is returned.

    # Parameters
    - `state`: the `state` that the last run returned, or `None` for the first.
    - `now`: the time of this run as ISO 8601 text with a UTC offset.
    - `days`: how far back the first run starts. A later run also starts there
      if the store no longer has the last commit that was read.
    - `pause`: seconds before each request to the store. After a failure, a
      request is made again after 30 and after 300 times as long.
    - `recheck_after`: seconds before the second read of a changed table.
    - `replay`: saved captures, each with `url` and either `text` or `error`,
      to use in place of the network.

    # Returns
    - A JSON-compatible dictionary. `state` is what the next run needs: the last
      commit read, and the versions, models, and names that were listed.
      `report` counts the `records` that were checked, and counts one again if it
      was also read after an edit or a move. It lists the `versions` that are
      newer than the bundled ones until the package ships them, and the `changes`,
      scores that a table or its evaluator no longer states. It lists once each of
      the `models` that has a result for a bundled version but is not in the
      package, and each of the `names` that resembles a bundled benchmark but is
      not one of its known names with a version. `unread` counts the records that
      could not be read whole, by source and reason, and the `edited` ones beyond
      the number that a run reads one by one. It also lists the tables that could
      not be read. `rewritten` tells that the store no longer has the last commit
      that was read, so that records can be missing. `sources` lists each source
      that had a result for a bundled benchmark, with the number in this run and
      the day of its last upload, `None` if unknown. `alert` tells whether a
      maintainer is needed. A store with no new or changed records for
      seven days is marked `stale`.

    # Raises
    - `CollectionError` if the records could not be read. The next run then
      starts from the same state.
    """
    moment = refresh._instant(utc_now() if now is None else now)
    if catalog is not None:
        return _discover(catalog, task, state, moment.isoformat(), policy, replay)
    if task is not None or policy is not None or (state and "seen" in state):
        raise ValueError("Supply a catalog for a task-specific discovery run")
    if state is None or state["format"] != _FORMAT:
        state = {
            "read_to": None,
            "versions": [],
            "models": {},
            "names": [],
            "uploads": {},
        }
    found = _Findings(state, moment.isoformat())
    listed_before = len(found.versions)
    since = (moment - timedelta(days=days)).isoformat()
    if replay is not None:
        replay = tuple(replay)
    saved = None if replay is None else saved_responses(replay)
    with nullcontext() if saved is None else capturing(saved):
        commits, start = _window(state["read_to"], since, pause)
        if commits:
            for commit, path, text in _records(commits, start, pause):
                found.add(commit, path, text)
    changes, tables = _reread(recheck_after, replay)
    changes = found.changes() + changes
    rewritten = state["read_to"] not in (None, start)
    # A manual run can consume the day's uploads before the scheduled run.
    # Start the clock at the first check if an older cursor has no timestamp.
    active_at = found.now if found.count else state.get("active_at", found.now)
    stale = moment - refresh._instant(active_at) >= timedelta(days=7)
    # A source counts from its first result for a bundled benchmark. A record that
    # no upload shows, such as a moved one, does not date it.
    for source in {*found.uploads, *found.results}:
        known = found.uploads.get(source)
        found.uploads[source] = found.uploaded.get(source, known)
    report = {
        "checked_at": found.now,
        "since": commits[0]["date"] if commits else None,
        "rewritten": rewritten,
        "stale": stale,
        "records": found.count,
        "versions": found.versions,
        "changes": changes,
        "models": found.models,
        "names": found.related,
        "unread": {
            "records": list(found.unread.values()),
            "edited": found.edited,
            "tables": tables,
        },
        "sources": [
            {
                "source": source,
                "results": found.results[source],
                "last_upload": uploaded,
            }
            for source, uploaded in sorted(found.uploads.items())
        ],
        "alert": bool(
            changes or tables or found.unread or found.edited or rewritten or stale
        )
        or len(found.versions) > listed_before,
    }
    state = {
        "format": _FORMAT,
        "read_to": commits[-1]["id"] if commits else start,
        "active_at": active_at,
        "versions": found.versions,
        "models": {name: sorted(keys) for name, keys in sorted(found.known.items())},
        "names": sorted(found.names),
        "uploads": dict(sorted(found.uploads.items())),
    }
    return deepcopy({"state": state, "report": report})


def _linked(entry):
    """Name a source as a link to what was read there."""
    return f"[{refresh._code(entry['source'])}]({entry['record']})"


def _folded(title, lines):
    """Hide a long list behind its title."""
    return [f"<details><summary>{title}</summary>", "", *lines, "", "</details>", ""]


def summary(report):
    """
    Describe a run in Markdown for a job summary.

    A name that comes from a source is quoted as code, and each link leads to the
    record in Every Eval Ever's store or to the page of a table.
    """
    code, counted = refresh._code, refresh._counted
    if "families" in report:
        lines = [f"## Benchmark discovery for {code(report['task'])}", ""]
        for group, title in (
            ("families", "Unknown benchmarks"),
            ("versions", "Untracked editions"),
        ):
            lines += [f"### {title}", ""]
            for item in report[group]:
                name = code(item["benchmark"])
                version = code(item["version"]) if item["version"] else ""
                url = quote(item["url"], safe=":/?#=+%&")
                lines.append(f"- {name} {version} at [{code(item['source'])}]({url})")
            lines.append("")
        for name, source in report["sources"].items():
            if source["error"]:
                lines.append(f"- Could not read {code(name)} ({code(source['error'])})")
        return "\n".join(lines) + "\n"
    since = f" since {report['since'][:10]}" if report["since"] else ""
    records = counted(report["records"], "record")
    lines = [
        f"## Benchmark discovery at {report['checked_at']}",
        "",
        f"Checked {records} that Every Eval Ever added or changed{since}.",
        "",
    ]
    if report["stale"]:
        lines += ["No new or changed records in at least seven days.", ""]
    if report["rewritten"]:
        gone = "The last commit that was read is gone from its history"
        lines += [f"{gone}, so records can be missing here.", ""]
    if report["versions"]:
        lines += ["### Newer versions than the bundled ones", ""]
        lines += [
            f"- {entry['benchmark']} {code(entry['version'])} at {_linked(entry)}, "
            f"listed since {entry['listed_at'][:10]}"
            for entry in report["versions"]
        ] + [""]
    if report["changes"]:
        lines += ["### Bundled scores that a source no longer states", ""]
        lines += [
            f"- {code(entry['result'])} at {_linked(entry)}"
            for entry in report["changes"]
        ] + [""]
    if report["models"]:
        lines += ["### Models that are new to this list", ""]
        listed = defaultdict(list)
        for entry in report["models"]:
            listed[f"{entry['benchmark']} {entry['version']}"].append(
                f"- {code(entry['model'])} at {_linked(entry)}"
            )
        for name, rows in listed.items():
            lines += _folded(f"{name}: {counted(len(rows), 'model')}", rows)
    if report["names"]:
        lines += ["### Names that look like a bundled benchmark", ""]
        lines += _folded(
            counted(len(report["names"]), "name"),
            [
                f"- {code(entry['name'])} at {_linked(entry)}"
                for entry in report["names"]
            ],
        )
    unread = report["unread"]
    if any(unread.values()):
        lines += ["### Not read", ""]
        lines += [
            f"- {counted(entry['records'], 'record')}, the first at {_linked(entry)}: "
            f"{code(entry['error'])}"
            for entry in unread["records"]
        ]
        if unread["edited"]:
            edited = counted(unread["edited"], "record")
            lines += [f"- {edited} beyond those that a run reads one by one"]
        lines += [
            f"- {_linked(entry)}: {code(entry['error'])}" for entry in unread["tables"]
        ] + [""]
    lines += [
        "### Sources with results for a bundled benchmark",
        "",
        "| Source | Results in this run | Last upload |",
        "| --- | ---: | --- |",
    ]
    for row in report["sources"]:
        source = code(row["source"]).replace("|", r"\|")
        uploaded = row["last_upload"] or "Unknown"
        lines += [f"| {source} | {row['results']} | {uploaded} |"]
    return "\n".join(lines) + "\n"
