PYTHON ?= python3
.PHONY: test e2e verify demo
test:
	$(PYTHON) -B -m unittest discover -s tests -v
	$(PYTHON) -B -m unittest discover -s benchmarks/driver-lab -v
e2e:
	LAB_E2E=1 $(PYTHON) -B -m unittest discover -s tests -v
verify:
	$(PYTHON) -B -m benchmarks.checkout.measure evidence/native --native-pair --score-only
	$(PYTHON) -B -m benchmarks.checkout.measure evidence/checkout --score-only
demo:
	$(PYTHON) -B -m agent_browser --engines native,blood --matcher playwright

.PHONY: agent-checks
agent-checks:
	node --test benchmarks/agent-loop/protocol.test.mjs
	node benchmarks/agent-loop/verify.mjs
