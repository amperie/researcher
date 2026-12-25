# Researcher

Researcher turns a question into a series of experiments. It keeps the evidence, results, and reasoning behind each decision together in a **campaign**. Each **trial** tests one approach.

1. **Research.** Search papers, consult prior results, and score the evidence for relevance.
2. **Ideation.** Generate competing hypotheses, challenge their assumptions, and design a test that can distinguish them.
3. **Experimentation.** Plan the test, generate and validate code when needed, run trials, and compare the results with a baseline.

The **scientific director** reviews the evidence and recommends what to do next. It can send a parameter change back to testing, close an unpromising branch, or request fresh research. The framework checks each decision against the campaign’s limits and stopping rules.

![Example workflow with the scientific director routing work back to ideation and implementation](docs/screenshots/workflow.png)

**Profiles** let you adapt the workflow to your field. Choose the steps, prompts, and models for each role. OpenAI and Anthropic models are built in. Custom providers can bring other models, data sources, and experiment tools into the workflow.

## Follow a campaign

In **Campaign tree**, expand **Runs & records** to see individual trials. Choose **All Runs** for a chronological view, or filter by profile, machine, and status.

In the example below, a straight line competes with a constant prediction on three independently generated datasets. The review reports three wins. Select a point under **Across trials** to check what counted as a win.

![Campaign tree with three trials and their shared review](docs/screenshots/campaign.png)

## Check the evidence

Trial 12 compares both predictions on 120 unseen samples. The line’s mean absolute error was **0.117**, compared with **0.949** for the constant. Lower is better. Open **Artifacts** to inspect individual predictions, or **Changes** to see what the trial added.

![Trial 12 showing the measured errors for both models](docs/screenshots/trial.png)

## Try a different workflow

Start with a brainstorm if the question is still open, or bring an existing plan straight to implementation. A model researcher might test whether activation patterns predict unreliable answers. A trading researcher might compare an entry rule with and without a market filter across successive time periods.

[Campaign examples](examples/) · [Developer guide](docs/getting-started.md) · [Provider interface](docs/providers.md)

### Building extensions

Start with the [AI-oriented extension authoring guide](docs/extensibility/index.md)
and runnable examples in `examples/extensions/`. Validate new manifests,
campaigns, and evidence views with the installed `researcher-contract` command.
The new declarative semantic workspace is available at `/ui`; the legacy
Explorer remains at `/` for rollout and rollback. Providers can opt into the
[versioned semantic presentation contract](docs/extensibility/semantic-presentation.md)
without changing their existing methods or adding frontend code. The
[normative UX engineering specification](docs/ux-engineering.md) defines the
reviewed component extension process; arbitrary plugin frontend registration
is unsupported. See the [Explorer guide](web/README.md) for verification.
