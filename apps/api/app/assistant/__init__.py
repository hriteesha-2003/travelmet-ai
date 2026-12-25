"""The trip assistant's workflow (§10.9, ASST-01–ASST-04, T-302 onward).

A small graph apart from planning: one LLM node that first picks read-only lookups
(the itinerary, the budget, the weather, nearby places), then answers from what they
found. It never writes: a change it suggests is a proposal the traveller applies
(T-304). Its HTTP side, history and storage are in app/modules/assistant.
"""
