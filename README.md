# Who-Serves-What

Who Serves What starts with one question: which host-and-base pairs may receive
your raw data and will serve your own adapter? Nothing is built yet; this page
describes the plan.

- A **host** is a service that runs a model and answers requests to it.
- A **base** is the model that an adapter is added to.
- An **adapter**, such as a [LoRA](https://arxiv.org/abs/2106.09685), is a small
  set of weights that changes what the base does and leaves the base's own
  weights as they were.

The question has two parts because an offering can serve your own adapter yet
require that you train it on the host's infrastructure. The host then obtains
your raw data.

## Dimensions

- Adapter support: does an offering serve adapters trained elsewhere, only
  adapters trained on the host's platform, or none?
- Data handling, a second dimension to consider: what do an offering's terms say
  about the data the host receives, including personal data?

The two stay separate because adapters are not used only with personal data.

## Planned design

- Prefer automated discovery to hardcoded rows.
- Return JSON. A collector is a function that looks up the answers for a host and
  returns them as JSON records; saving them to a file is a separate, optional
  step.
- Depend on no other comparison site, so that changes there do not force changes
  here.
- Write the code in Python, imported as `who_serves_what`.
