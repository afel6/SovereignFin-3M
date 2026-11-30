"""Fixed reply texts and warning codes. No text quotes the question or holds a number."""

REFUSED = (
    "I can't help with that request. I answer questions about company filings and the "
    "synthetic ERP data."
)
NOT_FOUND = "I could not find a supported answer in the company filings or the synthetic ERP data."
CLARIFY = "Which company do you mean? Please name the company and ask again."
PERIOD_NOT_COVERED = "The synthetic ERP data does not cover the period named in the question."
UNKNOWN_COMPANY = "I could not find that company in the company filings or the synthetic ERP data."
YEAR_NOT_COVERED = "The company filings I can search do not cover the period named in the question."

TEXTS = (REFUSED, NOT_FOUND, CLARIFY, PERIOD_NOT_COVERED, UNKNOWN_COMPANY, YEAR_NOT_COVERED)

W_ROUTING_FALLBACK = "ROUTING_FALLBACK"
W_NO_MATCHING_QUERY = "NO_MATCHING_QUERY"
W_PERIOD_NOT_COVERED = "PERIOD_NOT_COVERED"
W_DATES_IGNORED = "DATES_IGNORED"
W_TOO_MANY_COMPANIES = "TOO_MANY_COMPANIES"
W_OTHER_COMPANY_PASSAGES_DROPPED = "OTHER_COMPANY_PASSAGES_DROPPED"
W_SQL_NOT_RUN = "SQL_NOT_RUN"
W_ANOMALY_NOT_RUN = "ANOMALY_NOT_RUN"
# The top scores read hold no hit in the named years, and more scores were not read.
W_ANOMALY_TRUNCATED = "ANOMALY_TRUNCATED"
W_KG_NOT_READY = "KG_NOT_READY"
W_UNKNOWN_COMPANY = "UNKNOWN_COMPANY"
W_OUT_OF_CORPUS_YEAR = "OUT_OF_CORPUS_YEAR"
W_PRUNED = "PRUNED"
W_UNVERIFIED = "UNVERIFIED"
