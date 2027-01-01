#!/bin/sh
# The compose stack's one-shot `migrate` service: the schema, then the stored graphs.
#
# A database with no stored graphs is seeded from graphs/ with root graphs activated (what
# `make seed-graphs` does). A database that already has graphs only gets new id@versions
# from graphs/ imported, never activated: activating on every start would put back a graph
# the owner took offline. There a refused import (an id@version whose stored
# content differs from the file) is reported and the stored graphs are kept, so the stack
# still starts. Running it again changes nothing.
set -eu

alembic upgrade head

if rengine graph list | grep -q '^No stored graphs'; then
  echo "migrate: empty graph store; seeding graphs/ (root graphs activated)"
  rengine graph import graphs/ --activate
else
  echo "migrate: graphs already stored; importing new versions from graphs/ (none activated)"
  if ! rengine graph import graphs/; then
    echo "migrate: some graphs in graphs/ were refused (see above); the stored graphs are kept" >&2
  fi
fi
