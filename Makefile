.PHONY: test eval

test:
	cd backend && python -m pytest -q

eval:
	python -m eval
