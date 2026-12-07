"""Test defaults: the suite runs in lab mode (public Anvil keys, lab JWT secret) unless a test
builds its own Settings. A real deployment never sets LAB_MODE (see README, "Giới hạn và mô hình
lưu ký")."""

import os

os.environ.setdefault("LAB_MODE", "true")
