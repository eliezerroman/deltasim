# LLM profiles for tests

Test values only, every one a hypothesis: LLM profiles on devices of the
library that have none, so that the unit tests can put an agent on a host
(`qwen3-1-7b-xeon-test`, theoretical, on `xeon-e5645`) or on every UE
(`qwen3-1-7b-rpi4-test`, measured, on `raspberry-pi-4-fp32`). The tests copy
them into a temporary `configs/profiles/`; they are not in the library.
