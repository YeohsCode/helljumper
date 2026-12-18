# Helljumper project rules

## No mock — explicit user requirement, 2026-12-17

- This project prohibits mock inference backends, simulated model responses, hardcoded semantic events, and silent fallback from a real model to any substitute.
- Do not implement, restore, advertise, or use a mock backend to demonstrate or accept a feature.
- If checkpoint weights, a real adapter, hardware support, or a reference environment are missing, fail explicitly and report the feature as unavailable or unverified. Never manufacture a passing result.
- Model acceptance requires an actual identified checkpoint, pinned revision/checksums, actual inference, and recorded real output. Downloading weights alone does not prove inference works.
- Engineering unit tests (e.g. timestamp arithmetic, chunk boundaries, coordinate transforms) verify only those functions. They must never be reported as evidence of model correctness, streaming inference, GUI task success, or project acceptance.
- Deterministic generated input may exercise data-processing algorithms, but must not produce simulated model judgments or stand in for real inference results.
- Latest user direction (2026-12-18) supersedes the previous OSWorld acceptance requirement: prioritize real macOS usability, correctness and speed. Ubuntu, virtual machines and official OSWorld scores are not prerequisites; official scores are comparison references. Prioritize the actual TravelHub site over small fixture popups. Place test windows on a non-primary display. Local diagnostic cases establish only the capabilities actually exercised; never imply general task success or parity from a smoke test.
- Do not use mocked platform APIs, monkeypatch permission results, fake executors, or other test doubles as substitutes for real capabilities. Pure functions may be tested with ordinary input data; external capability checks must exercise the actual implementation.

## Browser preference — explicit user requirement, 2026-12-17

- Use the Codex built-in browser for browser work on this project. Do not use ego-browser.
- Browser login and local Hugging Face CLI credentials are separate capabilities. Report their scope explicitly; a CLI authentication failure does not prove that the browser is logged out.

## Streaming cache updates — latest explicit user requirement, 2026-12-17

- Keep persistent instructions separate from expirable visual turns; never pin the first screen with the instructions.
- Compare previous and incoming frames with the actual model before updating page caches. Refresh both attention and recurrent visual state on a model-confirmed content change, preserving the text-only instruction anchor.
- Answer follow-up questions directly from the updated streaming cache, with no additional image encoding. Independent screenshot judging is a superseded diagnostic, not the streaming solution.

## Distinct detail cases — explicit user clarification, 2026-12-17

- Editing supplier B's own detail content and switching the detail panel from B to C are separate cases. For the former, ask “B的详情变了吗?”; for the latter, ask “报价详情面板显示的信息变了吗?”.
- Do not use a target-instruction change as evidence that B's own detail changed. Report pre-refresh comparison answers and post-update committed-cache answers separately.
- The fixture's detail area must be a distinct section with the visible title “报价详情面板”, matching the name used in the question. Preserve this title when changing the section's content.

## Native streaming architecture — accepted user direction, 2026-12-18

- Native `assist` uses `stream`: continuous video into EfficientStream, committed-cache queries, then text-only planning in a persistent task conversation. Do not restore a screenshot-per-decision loop as the normal path.
- Source frame, timestamp, generation and cache commit must accompany visual answers. Unknown, stale, incomplete or malformed results must remain explicitly unavailable.
- Named targets must be grounded from the real video state. Do not substitute AX controls, OCR, guessed coordinates or an unannounced screenshot model when grounding fails.
- A posted input is a receipt, not proof of success. Subsequent video must establish its visible result before continuing a dependent action batch.
- Latest authorization (2026-12-18): continue step 3 on the non-primary-display TravelHub window, including real input and subsequent video confirmation. The earlier start-only boundary is superseded.
