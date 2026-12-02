# Synthetic audio provenance

These six arrays were copied byte-for-byte from existing local Phase 9 fixtures
on December 3, 2026. They were previously generated with authorized Edge TTS,
en-US-EmmaNeural, normal synthesis rate; no new provider calls or recordings.
Format: float32 mono at 16 kHz. Original generation script:
`scratch/phase9_benchmark.py`. Padding boundaries are amplitude-derived proxies.

- yes: "Yes."
- letter: "B."
- first: "I have"
- second: "Medicare Part A and Part B."
- background: "The train leaves tomorrow morning. Please put the shopping on the table."
- echo: "Hello, this is Lisa. How are you doing today?"

The benchmark generates deterministic fan/keyboard/office noise, attenuations,
pauses and overlap in memory. They are synthetic acoustic surrogates, not measured
office noise, actual device AGC or simultaneous human speakers.
