#!/bin/bash
# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
cd "$(dirname "$0")"
umask 077
exec /bin/bash ./launcher.sh
