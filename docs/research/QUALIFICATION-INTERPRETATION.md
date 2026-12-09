# Interpretation of the synthetic qualification

Status: Experimental / Draft / HOLD. This note interprets software results; it
does not admit any physical H1–H8 hypothesis or a stock-hardware no-go.

## What the frozen evaluation establishes

The frozen spatial campaign contains six independently named simulated board
pairs and 78 captures: four rotations at three offsets, plus one absent case per
pair. Its joint board/pair/session split assigns 52 captures to training, 13 to
calibration and 13 to evaluation. Only one pair is held out for evaluation, and
all captures use the same declared synthetic environment.

| Conditional pose-feature estimator | Features | Accepted correctly | False accepts | Unknown/ambiguous |
|---|---:|---:|---:|---:|
| Seven receiver channels, four coded source modes | 28 | 12/13 | 0 | 1/13 |
| One receiver channel, four coded source modes | 4 | 12/13 | 0 | 1/13 |
| Seven receiver channels, one coded source mode | 7 | 0/13 | 0 | 13/13 |

The 12 accepted cases are the 12 present poses; the absent case remains unknown.
The one-channel result does not establish an advantage from seven receiver
channels, nor does it show that one physical touch input suffices. Four invented,
independently coded source-response coefficients remain available to that
estimator, and the original full-channel observability gate is held fixed.

The one-mode estimator fails the global calibration-readiness rule because of
missing or confounded classes. Its zero coverage demonstrates conservative
rejection by this estimator; it is not proof that every pose carries zero
information in one source mode. Each ablation uses the same group assignment and
its own training/calibration fit. No ablation is selected using evaluation scores.

The reported 24.25% Wilson upper error bound assumes independent accepted samples;
12 poses from one pair are not 12 independent board-pair replications. Scores are
diagnostic, not calibrated probabilities. No environmental, manufacturing or
physical-board generalization follows from this split. The separately frozen
orientation-alias model has a different held-out pair and rejects all 13 cases;
this is not a paired empirical comparison between fields.

## Independent seeds and dependent controls

The qualification tool uses master control seed 825110, separate from the frozen
campaign seed 2903 and split seed 6133. Its 12 primary conditions generate distinct
raw draws, all on the same simulated identity pair, `sim-a`/`sim-b`. They are
software stress cases, not a distribution of repeated physical experiments.

The wrong-code and fixture-label controls deliberately reuse the aligned raw
capture. They are marked `independent_replicate: false` and never enter the
training/evaluation split. There are 14 control conditions, not 14 independent
replications. Re-running a frozen seed reproduces a result; it does not add a
new independent observation.

The code-permutation diagnostic uses 39 shuffles in these runs, so its smallest
reported value is 0.025. Common-ground and board-fingerprint fields also achieve
this value despite lacking useful pose attribution. A small permutation value
therefore does not prove adjacency, a coupling mechanism, or physical accuracy.

## Two different label controls

The fixture-label control changes both representations of the quarter-turn label
while preserving raw observations. The expected result is an unchanged accepted
observation: labels should not become predictive features. This is a label
invariance check on one capture, not a statistical shuffled-label null test or a
test that detects incorrect operator labels.

The separate training-label permutation changes training targets while leaving
calibration and evaluation labels unchanged. The resulting model fails global
calibration readiness and returns unknown for all 13 evaluation cases. Report
this as rejection of an unsupported calibration, not as chance-level classifier
accuracy: no predictions were accepted.

## Qualification guards and proposed result language

The four positive controls must accept the exact independent fixture transform.
The eight primary negative controls and wrong-code control must emit neither a
transform nor an accepted graph edge. Unknown and ambiguous remain distinct
diagnoses; both satisfy the required refusal. The common-ground/no-neighbour
counterexample is included in these guards. Seven assembly scenarios exercise
the raw-signal software path or, for contradiction handling, an explicitly
labelled graph-fault fixture. Only the simulated left receiver edge is supported.

Suggested report wording:

> The software recovers supported poses in an explicitly invented coupling field
> and rejects the tested absent, confounded, missing-data and ambiguous cases.
> A single held-out synthetic pair yielded 12 correct accepted poses and one
> unknown absent case. One receiver channel retained the same conditional result,
> while one source mode failed calibration and withheld all poses. These results
> validate reproducible software behavior and expose assumptions to test; they
> do not establish physical coupling, four-edge observability or stock-board
> self-assembly. Physical hypotheses remain unresolved pending actual-board
> identification and the authorized measurement campaigns.

Final qualification must be regenerated from the final committed head. Interim
reports with `source_clean: false`, or reports explicitly skipping model rebuild,
must retain those qualifications and must not be presented as exact-head proof.
