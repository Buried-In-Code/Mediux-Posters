#!/usr/bin/env bash

COLUMNS=120 pdm run lumora --generate-help-preview
COLUMNS=120 pdm run lumora set --generate-help-preview
COLUMNS=120 pdm run lumora settings --generate-help-preview
COLUMNS=120 pdm run lumora sync --generate-help-preview
