#!/bin/sh
# Runs before nginx starts: the visit log folder (mounted from ./logs) must be writable by nginx.
mkdir -p /var/log/visits
chown nginx:nginx /var/log/visits
