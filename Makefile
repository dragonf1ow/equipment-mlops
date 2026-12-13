PYTHON ?= python3
.PHONY: preflight configure bootstrap up down prepare train register producer demo logs restore switch
configure:
	$(PYTHON) scripts/configure.py
preflight bootstrap up down prepare train register demo logs restore:
	$(PYTHON) scripts/manage.py $@
producer:
	$(PYTHON) scripts/manage.py producer --mode $(or $(MODE),normal) --rate $(or $(RATE),5) --count $(or $(COUNT),0)
switch:
	$(PYTHON) scripts/manage.py switch --version $(VERSION)
