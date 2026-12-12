# Open questions (Section 14)

1. Historical BTM signals: pending verification in the licensed terminal. The template-only visual run ended with zero signals. The updated EA explicitly loads BTM, reports calculation and object visibility, and appends signals to Common/Files. See the README smoke test. Compare captured time, score and levels to C10 before using a replay as historical evidence.
2. Signal bar: RESOLVED (user, 2026-12-11) - the bar whose close equals the entry line.
   C12 consequence: only the 00:05 bar closes at exactly 186.685 (00:00 closes 186.684).
   On 00:05, C3 margin is exactly 0 (close == Low of 21:55), so the strict rule rejects it.
   Should equality on C3 fail (spec: equality = fail), or should entry match use a tolerance
   that lets the 00:00 bar (4/4) win?
3. RESOLVED: 10 TPs, exactly 1R apart (verified on the XAUUSD dump: 3.67 apart on R=3.67).
4. "Normal" path swing definition (placeholder: fractal order 1).
5. RO_BE when in loss at 23:30: keep or close (default keep).
6. B3: the trigger and action cells are still cut off (the resent table shows only "`  Close − Kijun").
   Configurable placeholder: |Close - Kijun| > 2 x (R | ATR) -> exit | trail_tenkan | partial.
7. Server UTC offset / DST (placeholder +2, EU DST).
8. Rollover windows for NATGAS / WTISPOT / indices (run SessionExporter.mq5).
9. Section 14 text was truncated after "Can sign..." - please resend the rest.
