# Researcher

Researcher keeps a question, the experiments that test it, and the decisions that follow in one place. A **campaign** groups related work. A **trial** records one attempt. The **Experiment explorer** lets you follow either.

## Follow a campaign

In **Campaign tree**, expand **Runs & records** to see individual trials. Choose **All Runs** for a chronological view, or filter by profile, machine, and status.

In the example below, a straight line competes with a constant prediction on three independently generated datasets. The review reports three wins. Select a point under **Across trials** to check what counted as a win.

![Campaign tree with three trials and their shared review](docs/screenshots/campaign.png)

## Check the evidence

Trial 12 compares both predictions on 120 unseen samples. The line’s mean absolute error was **0.117**, compared with **0.949** for the constant. Lower is better. Open **Artifacts** to inspect individual predictions, or **Changes** to see what the trial added.

![Trial 12 showing the measured errors for both models](docs/screenshots/trial.png)

## Choose a workflow

- **Explore an idea.** Brainstorm alternatives, challenge assumptions, and turn a promising idea into a proposal.
- **Run a comparison.** A profile supplies the methods and measures for a particular field. A model researcher might test whether activation patterns predict unreliable answers. A trading researcher might compare an entry rule with and without a market filter across successive time periods.
- **Decide what to try next.** In campaigns with a scientific director, select a decision to read its reasoning. The director can request more research, revise an implementation, repeat validation, or close a branch. A proposed next step still needs a recorded result.

[Campaign examples](examples/) · [Developer guide](docs/getting-started.md) · [Provider interface](docs/providers.md)
