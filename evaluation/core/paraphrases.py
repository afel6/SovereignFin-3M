"""Question wordings for held-out database questions and the ERP half of two-source ones."""

HELDOUT_TEMPLATES: dict[str, tuple[str, ...]] = {
    "vendors": (
        "Give me the number of distinct vendors on the invoices of {name}.",
        "Across all time, how many different suppliers has {name} been invoiced by?",
        "Count the unique vendors that appear in the invoice records of {name}.",
        "how many separate payees show up on {name}'s bills overall?",
        (
            "I need the size of the vendor base of {name}: how many distinct vendors "
            "are there on its invoices, regardless of date?"
        ),
    ),
    "unpaid": (
        "How many invoices of {name} are still outstanding?",
        "Show me the count of open, unpaid bills for {name}, across all periods.",
        "Give me the number of invoices {name} has not paid yet.",
        "what's the total number of {name}'s invoices that remain unpaid?",
        (
            "Looking at the accounts payable records of {name} over all time, how many "
            "invoices have not yet been settled?"
        ),
    ),
    "spend": (
        "How much has {name} spent with its vendors in total?",
        "Give me the combined amount of all invoices for {name}, over all time.",
        "Sum up every invoice of {name}: what is the grand total?",
        "what's the overall amount {name} has paid out to suppliers across all bills?",
        (
            "Across its whole invoice history, what is the total value of the invoices "
            "received by {name}?"
        ),
    ),
    "largest": (
        "List the five biggest invoices of {name} dated in 2023.",
        "Show me the top 5 invoices by amount for {name} with an invoice date in 2023.",
        "Which five bills issued to {name} in 2023 were the largest?",
        "what were {name}'s 5 largest supplier invoices from 2023?",
        ("From the invoices of {name} dated in 2023, pull out the five with the highest amounts."),
    ),
    "late": (
        "Which suppliers did {name} pay over 15 days past the due date on 2023 invoices?",
        (
            "List the vendors {name} paid late, more than 15 days after the due date, "
            "for invoices dated 2023."
        ),
        "Name the payees that {name} settled more than 15 days overdue on bills dated in 2023.",
        "which vendors got paid by {name} over 15 days late on their 2023 invoices?",
        (
            "For invoices dated in 2023, show me the vendors that {name} paid more "
            "than 15 days after the invoice was due."
        ),
    ),
    "anomalies": (
        "Show me the five most anomalous transactions of {name}.",
        "List the 5 transactions of {name} with the highest anomaly scores.",
        "Which five payments by {name} stand out as the most unusual?",
        "what are the top 5 most suspicious transactions in the books of {name}?",
        (
            "Pull up the five transactions of {name} that the anomaly scoring ranks "
            "as the most irregular."
        ),
    ),
}

ERP_CLAUSES: dict[str, tuple[str, ...]] = {
    "vendors": (
        "Also, from its accounts payable records, how many distinct vendors does {name} have?",
        "Separately, per the ERP data, how many different suppliers appear on invoices of {name}?",
        "And in the payables system, what is the number of unique vendors for {name}?",
    ),
    "unpaid": (
        "Also, according to its ERP data, how many invoices of {name} are still unpaid?",
        (
            "Separately, what do the accounts payable records show as the count of open "
            "invoices for {name}?"
        ),
        "And in the payables system, how many bills has {name} not paid yet?",
    ),
    "spend": (
        "Also, per its ERP records, what is the total amount of all invoices of {name}?",
        (
            "Separately, how much has {name} spent with vendors overall, according to its "
            "payables data?"
        ),
        "And based on its invoice records, what is the combined value of every invoice of {name}?",
    ),
    "largest": (
        "Also, from its ERP data, what is the single largest invoice of {name} dated in 2023?",
        (
            "Separately, which invoice dated 2023 is the biggest one in the payables "
            "records of {name}?"
        ),
        "And in its accounts payable records, what was the largest 2023 invoice for {name}?",
    ),
}
