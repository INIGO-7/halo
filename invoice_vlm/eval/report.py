"""Renders an aggregated metrics dict as a Markdown summary for a report."""

_HEADLINE_LABELS = {
    "doc_exact": "doc_exact (primary)",
    "doc_exact_valid": "doc_exact with schema-valid JSON",
    "json_valid": "json_valid",
    "arith_consistent": "arith_consistent",
    "field_accuracy": "mean field accuracy",
    "line_f1": "line F1",
}
_BREAKDOWN_COLUMNS = ("doc_exact", "json_valid", "field_accuracy", "line_f1", "arith_consistent")


def _pct(value: float | None) -> str:
    # metrics.json stores NaN as null.
    return "n/a" if value is None or value != value else f"{100 * value:.1f}"


def render_markdown(metrics: dict) -> str:
    """The headline table, per-field accuracy, line metrics, breakdowns and cost, as GitHub Markdown."""
    headline = metrics["headline"]
    weights = ", ".join(f"{c} {w:.2f}" for c, w in headline["channel_weights"].items())
    boot = headline["bootstrap"]
    out = [
        f"## {metrics['model']} on {metrics['split']}",
        "",
        f"eval_version {metrics['eval_version']} ({metrics.get('eval_status', 'frozen')}), {metrics['n_docs']} documents, "
        f"{metrics['n_missing_predictions']} missing predictions, {metrics['n_errors']} errors. "
        f"Channel weights: {weights}. {int(boot['confidence'] * 100)}% CI: percentile bootstrap, "
        f"{boot['replicates']} replicates, seed {boot['seed']}.",
        "",
        "| Metric (channel-weighted, %) | Value | 95% CI |",
        "|---|---|---|",
    ]
    for name, label in _HEADLINE_LABELS.items():
        m = headline["metrics"][name]
        out.append(f"| {label} | {_pct(m['value'])} | {_pct(m['ci_low'])} – {_pct(m['ci_high'])} |")
    overall = metrics["overall"]
    out += ["", "| Field (unweighted accuracy, %) | Value |", "|---|---|"]
    out += [
        f"| {name.removeprefix('field.')} | {_pct(value)} |"
        for name, value in overall.items()
        if name.startswith("field.")
    ]
    out += [
        "",
        f"Lines (micro): precision {_pct(overall['line_precision'])}, recall {_pct(overall['line_recall'])}, "
        f"F1 {_pct(overall['line_f1'])}, amount accuracy on matched lines {_pct(overall['line_amount_accuracy'])}. "
        f"Labels that pass the arithmetic check: {_pct(overall['label_arith_consistent'])}.",
    ]
    for name, groups in metrics["breakdowns"].items():
        out += [
            "",
            f"| {name} | n | " + " | ".join(_BREAKDOWN_COLUMNS) + " |",
            "|---" * (len(_BREAKDOWN_COLUMNS) + 2) + "|",
        ]
        for group, m in groups.items():
            out.append(f"| {group} | {m['n']} | " + " | ".join(_pct(m[c]) for c in _BREAKDOWN_COLUMNS) + " |")
    cost = metrics["cost"]

    def num(value):
        # A run without latency or cost (predictions written by hand) leaves these unset.
        return "n/a" if value is None or value != value else f"{value:.2f}"

    def mean(stats):
        return num(stats.get("mean"))

    out += [
        "",
        f"Cost and latency: {mean(cost['input_tokens'])} input and {mean(cost['output_tokens'])} output tokens per "
        f"document, {mean(cost['latency_s'])} s per document (p95 "
        f"{num(cost['latency_s'].get('p95'))} s), {num(cost['eur_per_1000_docs'])} EUR per 1,000 "
        f"documents (at {cost['eur_per_usd']} EUR/USD).",
        "",
        f"Diagnostic (not a versioned metric): {_pct(metrics['diagnostics']['tax_id_check_digit_valid'])} % of "
        f"{metrics['diagnostics']['tax_ids_checkable']} predicted NIF/CIF/VAT numbers have a valid check digit.",
        "",
    ]
    routing = metrics.get("routing")
    if routing:
        out += [
            f"no_factura routing: precision {_pct(routing['no_factura_precision'])}, recall "
            f"{_pct(routing['no_factura_recall'])} ({routing['n_gold_no_factura']} labelled, "
            f"{routing['n_pred_no_factura']} predicted). Invoices sent away as no_factura: "
            f"{routing['n_false_no_factura']} ({_pct(routing['false_no_factura_rate'])} % of invoices).",
            "",
        ]
    illegible = metrics.get("illegible")
    if illegible:
        out += [
            f"Illegible documents, outside every metric above: {illegible['n']}, doc_exact "
            f"{_pct(illegible['doc_exact'])} on them.",
            "",
        ]
    return "\n".join(out)
