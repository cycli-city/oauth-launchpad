"""Prices each kind of setup step: how long it takes and who can do it.

A model picks the step kinds. This table turns them into minutes, so two guides with the same steps
get the same estimate and a reader can disagree with one number instead of with a black box. The
ranges are our own estimates for a developer who has built an OAuth integration before.
"""

from __future__ import annotations

from dataclasses import dataclass

from .guide import Actor, StepKind


@dataclass(frozen=True)
class StepPrice:
    low: int
    high: int
    actor: Actor
    reason: str
    recurring: bool = False


_A, _T, _Y = Actor.AGENT, Actor.TOGETHER, Actor.YOU

STEP_PRICES: dict[StepKind, StepPrice] = {
    StepKind.CREATE_ACCOUNT: StepPrice(
        5, 15, _Y, "The account and the terms you accept have to be yours."
    ),
    StepKind.REGISTER_APP: StepPrice(
        10, 25, _T, "An agent can prepare every field; you sign in and create the app."
    ),
    StepKind.CONFIGURE_REDIRECT: StepPrice(
        5, 15, _T, "An agent can list the exact URLs; you save them in the provider's console."
    ),
    StepKind.CONFIGURE_CONSENT: StepPrice(
        15, 40, _T, "An agent can draft the copy; you publish it under your name."
    ),
    StepKind.CHOOSE_SCOPES: StepPrice(
        15, 45, _A, "An agent can map your API calls to the smallest set of scopes."
    ),
    StepKind.IMPLEMENT_FLOW: StepPrice(60, 240, _A, "Ordinary code an agent can write and test."),
    StepKind.TOKEN_LIFECYCLE: StepPrice(30, 120, _A, "Ordinary code an agent can write and test."),
    StepKind.WEBHOOKS: StepPrice(45, 180, _A, "Ordinary code an agent can write and test."),
    StepKind.TEST_FLOW: StepPrice(
        20, 60, _T, "An agent can run the checks; you sign in and give consent."
    ),
    StepKind.LEGAL_PAGES: StepPrice(
        60, 240, _T, "An agent can draft and host the pages; you are bound by what they say."
    ),
    StepKind.VERIFY_DOMAIN: StepPrice(
        10, 30, _T, "An agent can add the DNS record if it has access; you confirm ownership."
    ),
    StepKind.BUSINESS_VERIFICATION: StepPrice(
        30, 90, _Y, "It needs your company's legal documents and identity."
    ),
    StepKind.BRAND_ASSETS: StepPrice(
        20, 60, _T, "An agent can resize and format; you own the brand."
    ),
    StepKind.JUSTIFY_SCOPES: StepPrice(
        45, 120, _T, "An agent can draft from your code; you attest that it is true."
    ),
    StepKind.RECORD_DEMO: StepPrice(
        60, 180, _Y, "A person has to record the real product, sign-in included."
    ),
    StepKind.REVIEWER_ACCESS: StepPrice(
        20, 60, _T, "An agent can seed a test account; you hand over the credentials."
    ),
    StepKind.SECURITY_ASSESSMENT: StepPrice(
        960, 4800, _T, "An agent can fix findings; an outside assessor and you must sign off."
    ),
    StepKind.SUBMIT_REVIEW: StepPrice(
        20, 45, _Y, "Submitting makes legal statements on your behalf."
    ),
    StepKind.GO_LIVE: StepPrice(10, 30, _Y, "Publishing changes who can use your app."),
    StepKind.CUSTOMER_ADMIN_APPROVAL: StepPrice(
        10, 30, _Y, "Your customer's administrator decides; an agent can draft the request."
    ),
    StepKind.ONGOING_COMPLIANCE: StepPrice(
        30, 120, _Y, "Recertifying is a statement you make each year.", recurring=True
    ),
}
