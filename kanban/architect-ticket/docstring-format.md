# Docstring format

Shared contract. The one shape of a public docstring. `architect-ticket` writes every stub's docstring in it. `refactor-ticket`, `execute-ticket` and `review-diff` bring every public docstring the diff touched up to it.

A docstring tells a caller how to call the entry point. It promises nothing. The signature and the acceptance tests hold the behaviour, so the implementer owes those two and no line of docstring prose.

## The format

Four parts, in this order, written in the project's docstring syntax:

1. **Why-paragraph.** At most 50 words. What the entry point is for, when to call it, and any side effect a caller can observe, such as a file written or a message sent.
2. **Parameters.** Each parameter and what it means to the caller. In a language without type signatures, each line also names the parameter's type, per the project's convention.
3. **Return.** What the value is and what it means. An entry point that returns nothing says so with the language's plain none, such as `None` or `void`.
4. **Exceptions.** Each exception raised and what it tells the caller. Every one listed earns its own acceptance test.

Nothing goes beyond these four. No guarantees, no invariants, no edge-case notes, no account of how the body works. Behaviour a caller relies on belongs in a test.

## Which docstrings

- **Class.** The why-paragraph only.
- **Constructor, public method, public function.** The full format.
- **Private helper.** The project's own convention. With none, keep it minimal, one line or nothing.
- **Test and module docstrings.** Not covered here.

A docstring the diff **touched** is one the diff adds or edits, or one on an entry point whose signature the diff changes. Leave every other docstring as it is.

## Example

```python
def refund(order_id: str, amount: Decimal) -> Refund:
    """Return money to a customer for part or all of a paid order. Call it once
    support approves the refund. Emails the customer a receipt.

    Args:
        order_id: The paid order to refund.
        amount: How much to return, in the order's currency.

    Returns:
        The refund record, holding its id and the amount returned.

    Raises:
        OrderNotFound: No order has this id.
        RefundTooLarge: The amount is more than the order has left to refund.
    """
```
