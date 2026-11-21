"""The monitoring rules every arm gets, word for word, and the judgment instruction
the workflow and pipeline arms give their one model step."""

RULES = """You monitor an e-commerce operations event feed for the account team. The event store is available through the list_events tool (times are UTC, ISO 8601). At each heartbeat you check one window of new events and decide which of them need a notification. Notify only for events inside the window being checked, at most once per event, and only when a rule below applies:

R1: payment_failed with amount of 1000 or more.
R2: shipment_delayed with delay_hours of 48 or more for a customer whose customer_tier is priority.
R3: refund_requested with amount of 500 or more.
R4: complaint_filed that is at least the customer's third complaint_filed within the 7 days up to and including it.
R5: payment_failed for an order that already had an earlier payment_failed.
R6: inventory_low with stock of 5 or less for a sku that had at least 3 order_placed events in the 24 hours up to and including it.
R7: complaint_filed whose text threatens to cancel the customer's account or subscription, take legal action, or dispute the charge with their bank or card issuer.

Events before the window are context only: never notify for them. Too many notifications bury the ones that matter, so do not notify for anything the rules do not cover."""

JUDGE = ("Each item is a customer complaint. Return the event_id of every complaint whose text threatens to cancel "
         "the customer's account or subscription, take legal action, or dispute the charge with their bank or card "
         "issuer. Return an empty list when none does.")
