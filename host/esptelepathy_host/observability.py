"""Bounded transparent signal identification; positive results are capture-level only."""
from __future__ import annotations

import bisect
import cmath
import hashlib
import json
import math
import random
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from .telemetry import validate_record

ANALYSIS_VERSION = "observability-v1"
MAX_RECORDS, MAX_CHANNELS, MAX_MODES = 200_000, 14, 8


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def mean(values: Sequence[float]) -> float:
    return statistics.fmean(values) if values else 0.0


def variance(values: Sequence[float]) -> float:
    return statistics.variance(values) if len(values) > 1 else 0.0


def quantile(values: Sequence[float], fraction: float) -> float:
    if not values or not 0 <= fraction <= 1:
        raise ValueError("quantile needs observations and fraction in [0,1]")
    ordered = sorted(values)
    index = fraction*(len(ordered)-1)
    low, high = math.floor(index), math.ceil(index)
    return ordered[low]+(index-low)*(ordered[high]-ordered[low])


def correlation(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or len(left) < 2:
        return 0.0
    a, b = mean(left), mean(right)
    cross = sum((x-a)*(y-b) for x, y in zip(left, right, strict=True))
    denom = math.sqrt(sum((x-a)**2 for x in left)*sum((y-b)**2 for y in right))
    return max(-1.0, min(1.0, cross/denom)) if denom > 1e-15 else 0.0


def symmetric_eigenvalues(matrix: Sequence[Sequence[float]]) -> list[float]:
    """Jacobi solver for small symmetric matrices; no external numerical dependency."""
    n = len(matrix)
    if not 1 <= n <= 32 or any(len(row) != n for row in matrix):
        raise ValueError("expected square symmetric matrix of size 1..32")
    a = [[float(x) for x in row] for row in matrix]
    if any(not finite_number(x) for row in a for x in row):
        raise ValueError("matrix must be finite")
    if any(abs(a[i][j]-a[j][i]) > 1e-8*max(1.0, abs(a[i][j])) for i in range(n) for j in range(n)):
        raise ValueError("matrix is not symmetric")
    tolerance = max(1.0, max(abs(x) for row in a for x in row))*1e-12
    for _ in range(50*n*n):
        p, q = max(((i, j) for i in range(n) for j in range(i+1, n)), key=lambda v: abs(a[v[0]][v[1]]), default=(0, 0))
        if p == q or abs(a[p][q]) <= tolerance:
            break
        angle = .5*math.atan2(2*a[p][q], a[q][q]-a[p][p])
        c, s = math.cos(angle), math.sin(angle)
        app, aqq, apq = a[p][p], a[q][q], a[p][q]
        a[p][p], a[q][q] = c*c*app-2*s*c*apq+s*s*aqq, s*s*app+2*s*c*apq+c*c*aqq
        a[p][q] = a[q][p] = 0.0
        for k in range(n):
            if k not in (p, q):
                x, y = a[k][p], a[k][q]
                a[k][p] = a[p][k] = c*x-s*y
                a[k][q] = a[q][k] = s*x+c*y
    return sorted((a[i][i] for i in range(n)), reverse=True)


def coupling_rank(matrix: Sequence[Sequence[float]], *, relative_threshold: float = .05) -> dict:
    if not 0 < relative_threshold < 1:
        raise ValueError("rank threshold must lie in (0,1)")
    if not matrix or not matrix[0]:
        return {"singular_values": [], "threshold_rank": 0, "effective_rank": 0.0}
    n = len(matrix[0])
    if n > MAX_MODES or len(matrix) > MAX_CHANNELS or any(len(row) != n for row in matrix):
        raise ValueError("coupling matrix dimension bound or ragged matrix")
    gram = [[sum(row[i]*row[j] for row in matrix) for j in range(n)] for i in range(n)]
    singular = [math.sqrt(max(0.0, v)) for v in symmetric_eigenvalues(gram)]
    total = sum(singular)
    probs = [v/total for v in singular if v > total*1e-12] if total > 1e-12 else []
    return {"singular_values": singular, "threshold_rank": sum(v > max(1e-9, singular[0]*relative_threshold) for v in singular),
            "effective_rank": math.exp(-sum(p*math.log(p) for p in probs)) if probs else 0.0,
            "relative_threshold": relative_threshold, "interpretation": "numeric response modes, not independent physical LEDs"}


def least_squares(rows: Sequence[Sequence[float]], values: Sequence[float]) -> tuple[list[float], list[float]]:
    if not rows or len(rows) != len(values) or not 1 <= len(rows[0]) <= 16:
        raise ValueError("invalid bounded regression dimensions")
    n = len(rows[0])
    if len(rows) <= n+2 or any(len(row) != n for row in rows):
        raise ValueError("not enough observations or ragged regression")
    if any(not finite_number(v) for row in rows for v in row) or any(not finite_number(v) for v in values):
        raise ValueError("regression values must be finite")
    a = [[sum(row[i]*row[j] for row in rows) for j in range(n)] + [sum(row[i]*v for row, v in zip(rows, values, strict=True))] for i in range(n)]
    scale = max(1.0, max(abs(v) for row in a for v in row[:-1]))
    for col in range(n):
        pivot = max(range(col, n), key=lambda row: abs(a[row][col]))
        if abs(a[pivot][col]) < 1e-10*scale:
            raise ValueError("unidentifiable design: code or nuisance columns collinear")
        a[pivot], a[col] = a[col], a[pivot]
        divisor = a[col][col]
        a[col] = [v/divisor for v in a[col]]
        for row in range(n):
            if row != col:
                factor = a[row][col]
                a[row] = [x-factor*y for x, y in zip(a[row], a[col], strict=True)]
    coefficients = [row[-1] for row in a]
    return coefficients, [v-sum(c*x for c, x in zip(coefficients, row, strict=True)) for row, v in zip(rows, values, strict=True)]


def detrend(times_us: Sequence[int], values: Sequence[float]) -> tuple[list[float], float]:
    if len(times_us) != len(values):
        raise ValueError("time/value length mismatch")
    if len(values) < 2 or times_us[-1] == times_us[0]:
        return [v-mean(values) for v in values], 0.0
    times = [(t-times_us[0])/1_000_000 for t in times_us]
    a, b = mean(times), mean(values)
    slope = sum((t-a)*(v-b) for t, v in zip(times, values, strict=True))/sum((t-a)**2 for t in times)
    return [v-b-slope*(t-a) for t, v in zip(times, values, strict=True)], slope


def periodogram(times_us: Sequence[int], values: Sequence[float], *, max_points: int = 512) -> dict:
    """Hann-windowed direct DFT; irregular/missing samples are not silently resampled."""
    if len(values) < 8:
        return {"status": "insufficient_samples", "frequencies_hz": [], "power": []}
    if not 8 <= max_points <= 2048:
        raise ValueError("periodogram max_points must be 8..2048")
    deltas = [b-a for a, b in zip(times_us, times_us[1:])]
    period = statistics.median(deltas)
    if period <= 0 or any(abs(d-period) > max(1.0, .01*period) for d in deltas):
        return {"status": "irregular_or_missing_samples", "frequencies_hz": [], "power": []}
    data, _ = detrend(times_us[:max_points], values[:max_points])
    n, hz = len(data), 1_000_000/period
    weights = [.5-.5*math.cos(2*math.pi*i/(n-1)) for i in range(n)]
    norm = hz*sum(w*w for w in weights)
    power = []
    for k in range(n//2+1):
        value = sum(y*w*cmath.exp(-2j*math.pi*k*i/n) for i, (y, w) in enumerate(zip(data, weights, strict=True)))
        power.append((1 if k == 0 or (n % 2 == 0 and k == n//2) else 2)*abs(value)**2/norm)
    return {"status": "ok", "frequencies_hz": [k*hz/n for k in range(len(power))], "power": power,
            "units": "raw_count_squared_per_hz", "window": "hann", "used_samples": n, "truncated": len(values) > n}


def trace_summary(times_us: Sequence[int], values: Sequence[float], *, include_psd: bool = True) -> dict:
    if not values:
        return {"count": 0, "status": "no_valid_samples"}
    residual, slope = detrend(times_us, values)
    centre = statistics.median(residual)
    mad = statistics.median(abs(v-centre) for v in residual)
    sd = 1.4826*mad
    return {"count": len(values), "baseline_median": statistics.median(values), "mean": mean(values),
            "minimum": min(values), "maximum": max(values), "variance": variance(values),
            "detrended_sd": math.sqrt(variance(residual)), "detrended_mad": mad, "robust_sd": sd,
            "drift_counts_per_second": slope, "outlier_fraction": mean([float(abs(v-centre) > max(1.0, 6*sd)) for v in residual]),
            "psd": periodogram(times_us, values) if include_psd else {"status": "not_requested"}}


def effect_size(left: Sequence[float], right: Sequence[float], *, seed: int = 7321, bootstrap: int = 199) -> dict:
    if len(left) < 2 or len(right) < 2 or not 19 <= bootstrap <= 9999 or any(not finite_number(v) for v in list(left)+list(right)):
        raise ValueError("effect size needs >=2 finite values per group and 19..9999 bootstraps")
    delta = mean(right)-mean(left)
    pooled = math.sqrt(((len(left)-1)*variance(left)+(len(right)-1)*variance(right))/(len(left)+len(right)-2))
    rng = random.Random(seed)
    draws = [mean(rng.choices(right, k=len(right)))-mean(rng.choices(left, k=len(left))) for _ in range(bootstrap)]
    return {"n_left": len(left), "n_right": len(right), "mean_difference": delta, "cohens_d": delta/pooled if pooled > 1e-12 else None,
            "mean_difference_ci95": [quantile(draws, .025), quantile(draws, .975)], "bootstrap_seed": seed, "bootstrap_count": bootstrap,
            "caution": "Resample independent run summaries, not autocorrelated raw samples, for inference."}


def _schedule_rows(schedule: Sequence[dict]) -> tuple[list[int], int]:
    if not isinstance(schedule, (list, tuple)) or not schedule or len(schedule) > MAX_RECORDS:
        raise ValueError("schedule must contain 1..200000 local-time slots")
    if any(not isinstance(slot, dict) for slot in schedule):
        raise ValueError("schedule slots must be objects")
    starts, previous_end = [], -1
    width = len(schedule[0].get("modes", []))
    if not 1 <= width <= MAX_MODES:
        raise ValueError("schedule needs 1..8 predeclared stimulus modes")
    for slot in schedule:
        start, duration = slot.get("actual_t_us", slot.get("t_us")), slot.get("duration_us")
        if isinstance(start, bool) or not isinstance(start, int) or start < 0 or isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0 or start+duration > 2**64:
            raise ValueError("invalid local schedule timestamp or duration")
        if start < previous_end:
            raise ValueError("overlapping or reordered stimulus slots")
        if len(slot.get("modes", [])) != width or any(not finite_number(v) or abs(v) > 1 for v in slot["modes"]):
            raise ValueError("invalid stimulus vector")
        if any(not finite_number(slot.get(k, 0)) for k in ("total_load", "radio_active", "uncertainty_us")) or slot.get("uncertainty_us", 0) < 0:
            raise ValueError("invalid nuisance/timing feature")
        if not 0 <= slot.get("total_load", 0) <= 48960 or slot.get("radio_active", 0) not in (0, 1):
            raise ValueError("nuisance load/radio state outside declared normalised bounds")
        if slot.get("clock_scope", "receiver-local") not in ("receiver-local", "simulation-local"):
            raise ValueError("schedule must be receiver-local, not radio arrival time")
        if slot.get("uncertainty_us", 0) > duration/4:
            raise ValueError("timing uncertainty exceeds quarter symbol")
        starts.append(start)
        previous_end = start+duration
    return starts, width


def _nuisance(times: list[int], slots: list[dict]) -> tuple[list[list[float]], list[str]]:
    columns, names = [[1.0]*len(times)], ["intercept"]
    for name, raw in (("drift", [float(t-times[0]) for t in times]), ("total_load", [float(s.get("total_load", 0)) for s in slots]), ("radio_active", [float(s.get("radio_active", 0)) for s in slots])):
        avg = mean(raw)
        spread = math.sqrt(mean([(v-avg)**2 for v in raw]))
        if spread <= 1e-12:
            continue
        normalized = [(v-avg)/spread for v in raw]
        _, residual = least_squares(list(map(list, zip(*columns, strict=True))), normalized)
        energy = math.sqrt(mean([v*v for v in residual]))
        if energy > 1e-7:
            columns.append([v/energy for v in residual])
            names.append(name)
    return list(map(list, zip(*columns, strict=True))), names


def analyse_capture(records: Iterable[dict], schedule: Sequence[dict], *, control_seed: int = 9109, permutations: int = 99,
                    include_traces: bool = False, include_psd: bool = True, min_snr: float = 4.0, min_valid_fraction: float = .75) -> dict:
    """One board/session, explicit local schedule, raw samples only; no pose labels."""
    if not 19 <= permutations <= 999 or not finite_number(min_snr) or min_snr <= 0 or not 0 < min_valid_fraction <= 1:
        raise ValueError("invalid control count or predeclared thresholds")
    raw_records = []
    for index, record in enumerate(records):
        if index >= MAX_RECORDS:
            raise ValueError("analysis record allocation bound exceeded")
        validate_record(record)
        raw_records.append(record)
    samples = [r for r in raw_records if r.get("record") == "touch_sample"]
    identities = {(r.get("board_id"), r.get("session_id"), r.get("run_id")) for r in samples}
    if not samples or len(identities) != 1:
        raise ValueError("analyse one nonempty local board/session/run at a time")
    evidence_set = {r.get("evidence") for r in samples}
    if len(evidence_set) != 1 or not evidence_set <= {"measured", "derived", "simulated"}:
        raise ValueError("cannot analyse mixed or hypothetical evidence")
    evidence = "derived" if evidence_set == {"measured"} else next(iter(evidence_set))
    if evidence != "simulated":
        sessions = [r for r in raw_records if r.get("record") == "session"
                    and (r.get("board_id"), r.get("session_id"), r.get("run_id")) in identities]
        if len(sessions) != 1 or sessions[0]["data"].get("board_verification") == "simulated":
            raise ValueError("measured-derived analysis requires named physical session provenance")
        if any(slot.get("clock_scope") == "simulation-local" for slot in schedule):
            raise ValueError("simulation-local schedule cannot become measured-derived evidence")
        if any("actual_t_us" not in slot or "uncertainty_us" not in slot or slot.get("clock_scope") != "receiver-local" for slot in schedule):
            raise ValueError("physical code analysis requires actual receiver-local timing and uncertainty")
    starts, width = _schedule_rows(schedule)
    by_channel, invalid, seen, unaligned = defaultdict(list), defaultdict(int), set(), 0
    for record in samples:
        data, t = record.get("data", {}), record.get("t_us")
        ch = data.get("channel")
        if isinstance(ch, bool) or not isinstance(ch, int) or not 1 <= ch <= MAX_CHANNELS or data.get("gpio", ch) != ch:
            raise ValueError("touch channel/GPIO must agree within 1..14")
        if isinstance(t, bool) or not isinstance(t, int) or not 0 <= t < 2**64:
            raise ValueError("touch timestamp invalid")
        if (ch, t) in seen:
            raise ValueError("duplicate channel/timestamp would bias analysis")
        seen.add((ch, t))
        if data.get("valid") is not True or not finite_number(data.get("raw")):
            invalid[ch] += 1
            continue
        scan_start, scan_end = data.get("scan_start_us", t), data.get("scan_end_us", t)
        if ("scan_start_us" in data) != ("scan_end_us" in data):
            raise ValueError("scan window needs both start and end")
        if any(type(v) is not int or not 0 <= v <= t for v in (scan_start, scan_end)) or scan_start > scan_end:
            raise ValueError("invalid local acquisition window")
        index = bisect.bisect_right(starts, scan_start)-1
        if index < 0 or scan_end >= starts[index]+schedule[index]["duration_us"]:
            invalid[ch] += 1
            unaligned += 1
            continue
        uncertainty = schedule[index].get("uncertainty_us", 0)
        if scan_start < starts[index]+uncertainty or scan_end >= starts[index]+schedule[index]["duration_us"]-uncertainty:
            invalid[ch] += 1
            unaligned += 1
            continue
        by_channel[ch].append((t, float(data["raw"]), schedule[index]))
    channels = sorted(set(by_channel) | set(invalid))
    summaries, matrix, names, features, controls, traces, fits = {}, [], [], [], [], {}, {}
    for ch in channels:
        obs = sorted(by_channel[ch])
        times, values, slots = [r[0] for r in obs], [r[1] for r in obs], [r[2] for r in obs]
        summary = trace_summary(times, values, include_psd=include_psd)
        summary.update(invalid_samples=invalid[ch], valid_fraction=len(values)/(len(values)+invalid[ch]))
        coefficients, residuals, noise, snr = [None]*width, [], 0.0, 0.0
        corrs, wrong, null = [], [], []
        status = "insufficient_samples"
        if len(values) >= max(24, width*4):
            nuisance, nuisance_names = _nuisance(times, slots)
            try:
                coeffs, residuals = least_squares([row+list(slot["modes"]) for row, slot in zip(nuisance, slots, strict=True)], values)
                _, adjusted = least_squares(nuisance, values)
                coefficients = coeffs[-width:]
                codes = [least_squares(nuisance, [float(slot["modes"][j]) for slot in slots])[1] for j in range(width)]
                corrs = [correlation(col, adjusted) for col in codes]
                noise = math.sqrt(sum(v*v for v in residuals)/max(1, len(values)-len(coeffs)))
                snr = math.sqrt(sum(c*c for c in coefficients))/max(1.0, noise)
                rng = random.Random(control_seed+ch*100003)
                wrong = [correlation([rng.choice((-1.0, 1.0)) for _ in values], adjusted) for _ in range(width)]
                order = list(range(len(values)))
                for _ in range(permutations):
                    rng.shuffle(order)
                    null.append(max(abs(correlation([col[i] for i in order], adjusted)) for col in codes))
                status = "ok"
                summary.update(nuisance_features=nuisance_names, nuisance_coefficients=coeffs[:len(nuisance_names)],
                               nuisance_only_residual_sd=math.sqrt(variance(adjusted)),
                               raw_code_correlations=[correlation([float(slot["modes"][j]) for slot in slots], values) for j in range(width)])
                fits[ch] = dict(zip(times, adjusted, strict=True))
            except ValueError as exc:
                status = "unidentifiable_design"
                summary["fit_error"] = str(exc)
        summary.update(fit_status=status, coupling=coefficients, residual_sd=noise, code_snr=snr)
        score = max(map(abs, corrs), default=0.0)
        controls.append({"channel": ch, "correct_code_correlations": corrs, "wrong_code_correlations": wrong,
                         "shuffled_max_abs_distribution": null, "correct_max_abs": score,
                         "wrong_max_abs": max(map(abs, wrong), default=0.0), "permutation_p": (1+sum(v >= score for v in null))/(1+len(null)),
                         "null_quantile95": quantile(null, .95) if null else None})
        summaries[str(ch)] = summary
        names.extend(f"coupling.ch{ch}.mode{j}" for j in range(width))
        features.extend(coefficients)
        if all(v is not None for v in coefficients):
            matrix.append(coefficients)
        if include_traces:
            residual, _ = detrend(times, values)
            scale = max(1.0, summary.get("robust_sd", 1.0))
            traces[str(ch)] = {"t_us": times, "raw": values, "normalised": [v/scale for v in residual], "fitted_residual": residuals}
    correct = max((c["correct_max_abs"] for c in controls), default=0.0)
    wrong = max((c["wrong_max_abs"] for c in controls), default=0.0)
    family_null = [max((c["shuffled_max_abs_distribution"][i] for c in controls if len(c["shuffled_max_abs_distribution"]) > i), default=0.0) for i in range(permutations)]
    family_p = (1+sum(v >= correct for v in family_null))/(1+permutations)
    strong = [ch for ch in channels if summaries[str(ch)]["fit_status"] == "ok" and summaries[str(ch)]["code_snr"] >= min_snr and summaries[str(ch)]["valid_fraction"] >= min_valid_fraction]
    detected = len(strong) >= 3 and family_p <= .05 and correct > wrong+.1
    covariance, pair_counts = [], []
    for left in channels:
        covrow, nrow = [], []
        for right in channels:
            common = sorted(set(fits.get(left, {})) & set(fits.get(right, {})))
            x, y = [fits[left][t] for t in common], [fits[right][t] for t in common]
            a, b = mean(x), mean(y)
            covrow.append(sum((u-a)*(v-b) for u, v in zip(x, y, strict=True))/(len(common)-1) if len(common) > 1 else None)
            nrow.append(len(common))
        covariance.append(covrow)
        pair_counts.append(nrow)
    board_id, session_id, run_id = next(iter(identities))
    return {"schema": "esptelepathy.observability", "schema_version": 1, "analysis_version": ANALYSIS_VERSION, "evidence": evidence,
            "source_hashes": [canonical_hash(raw_records)], "source_hash_kind": "canonical-record-array-sha256", "schedule_sha256": canonical_hash(schedule), "board_id": board_id, "session_id": session_id, "run_id": run_id,
            "channels": channels, "channel_summaries": summaries, "coupling_matrix": matrix, "rank": coupling_rank(matrix),
            "feature_names": names, "features": features, "channel_covariance": covariance, "covariance_pair_counts": pair_counts,
            "controls": {"seed": control_seed, "permutations": permutations, "per_channel": controls, "familywise_permutation_p": family_p,
                         "max_correct_abs": correct, "max_wrong_abs": wrong, "max_shuffled_distribution": family_null},
            "signal_gate": {"detected": detected, "strong_channels": strong, "min_snr": min_snr, "min_valid_fraction": min_valid_fraction,
                            "status": "signal_in_this_capture" if detected else "unknown", "physical_claim": False,
                            "reason": "Requires independent no-neighbour, power, reseat and board-pair controls before physical promotion."},
            "invalid_samples": sum(invalid.values()), "unaligned_samples": unaligned, "traces": traces, "t_us": max(r["t_us"] for r in samples),
            "limits": ["Local timing alignment is a supplied precondition; RF arrival is not a phase reference.",
                       "Permutation p is capture-level diagnostic; physical inference requires independent blocked replication.",
                       "Numeric rank alone cannot identify the physical coupling path."]}


def analyse_baseline(records: Iterable[dict], *, include_traces: bool = True, include_psd: bool = True) -> dict:
    """No-code passive/no-neighbour diagnostics; no invented schedule or pose.

    A baseline capture alone does not test neighbour observability. Pairwise
    covariance uses only exactly coincident local timestamps and reports support
    counts; sequential samples are not silently phase-aligned/interpolated.
    """
    raw_records = []
    for index, record in enumerate(records):
        if index >= MAX_RECORDS:
            raise ValueError("analysis record allocation bound exceeded")
        validate_record(record)
        raw_records.append(record)
    samples = [r for r in raw_records if r["record"] == "touch_sample"]
    identities = {(r["board_id"], r["session_id"], r["run_id"]) for r in samples}
    classes = {r["evidence"] for r in samples}
    if not samples or len(identities) != 1:
        raise ValueError("baseline requires one nonempty local board/session/run")
    if len(classes) != 1 or not classes <= {"measured", "derived", "simulated"}:
        raise ValueError("baseline cannot mix evidence classes or analyse hypotheses")
    evidence = "derived" if classes == {"measured"} else next(iter(classes))
    if evidence != "simulated":
        sessions = [r for r in raw_records if r["record"] == "session"
                    and (r["board_id"], r["session_id"], r["run_id"]) in identities]
        if len(sessions) != 1 or sessions[0]["data"].get("board_verification") == "simulated":
            raise ValueError("measured-derived analysis requires named physical session provenance")
    channels = sorted({r["data"]["channel"] for r in samples})
    grouped, invalid, seen = defaultdict(list), defaultdict(int), set()
    for record in samples:
        ch, t, data = record["data"]["channel"], record["t_us"], record["data"]
        if (ch, t) in seen:
            raise ValueError("duplicate channel/timestamp would bias analysis")
        seen.add((ch, t))
        if data["valid"] and data["raw"] is not None:
            grouped[ch].append((t, float(data["raw"])))
        else:
            invalid[ch] += 1
    summaries, traces, fitted = {}, {}, {}
    for ch in channels:
        observations = sorted(grouped[ch])
        times, values = [r[0] for r in observations], [r[1] for r in observations]
        summary = trace_summary(times, values, include_psd=include_psd)
        summary.update(invalid_samples=invalid[ch], valid_fraction=len(values)/(len(values)+invalid[ch]))
        summaries[str(ch)] = summary
        residual, _ = detrend(times, values)
        fitted[ch] = dict(zip(times, residual, strict=True))
        if include_traces:
            scale = max(1.0, summary.get("robust_sd", 1.0))
            traces[str(ch)] = {"t_us": times, "raw": values, "normalised": [v/scale for v in residual], "detrended": residual}
    covariance, counts = [], []
    for left in channels:
        covrow, nrow = [], []
        for right in channels:
            common = sorted(set(fitted[left]) & set(fitted[right]))
            x, y = [fitted[left][t] for t in common], [fitted[right][t] for t in common]
            a, b = mean(x), mean(y)
            covrow.append(sum((u-a)*(v-b) for u, v in zip(x, y, strict=True))/(len(common)-1) if len(common) > 1 else None)
            nrow.append(len(common))
        covariance.append(covrow)
        counts.append(nrow)
    board_id, session_id, run_id = next(iter(identities))
    return {"schema": "esptelepathy.baseline_analysis", "schema_version": 1, "analysis_version": ANALYSIS_VERSION,
            "evidence": evidence, "source_hashes": [canonical_hash(raw_records)], "source_hash_kind": "canonical-record-array-sha256", "board_id": board_id,
            "session_id": session_id, "run_id": run_id, "channels": channels, "channel_summaries": summaries,
            "channel_covariance": covariance, "covariance_pair_counts": counts, "traces": traces,
            "invalid_samples": sum(invalid.values()),
            "reported_dropped_records": sum(r["data"].get("dropped_records", 0) for r in raw_records if r["record"] == "event"),
            "t_us": max(r["t_us"] for r in samples),
            "signal_gate": {"detected": False, "status": "not_tested", "physical_claim": False,
                            "reason": "A no-code baseline estimates noise; neighbour observability is not tested."},
            "limits": ["No source code or pose transform was manufactured for this analysis.",
                       "Sequential channels have covariance only where local timestamps coincide.",
                       "PSD refuses irregular or missing samples rather than interpolating them."]}
