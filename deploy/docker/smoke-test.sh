#!/usr/bin/env bash
# Runs the hub's image locked down, as compose.yaml does, and checks a node joins by invite,
# connects with its token, that a node without one is refused, and that the dashboard's page
# comes from the same port.
# Usage: deploy/docker/smoke-test.sh IMAGE
set -euo pipefail

image=$1
name=felix-smoke-$$
state=felix-smoke-$$
config=$(cd "$(dirname "$0")/../examples/cloud-hub" && pwd)/hub.toml
locked=(--read-only --cap-drop ALL --security-opt no-new-privileges:true)
mounts=(--volume "$config:/config/felix/hub.toml:ro" --volume "$state:/var/lib/felix")
# Keys the providers accept at start; nothing here reaches them.
keys=(--env GLADIA_API_KEY=smoke --env ELEVENLABS_API_KEY=smoke --env ANTHROPIC_API_KEY=smoke)

trap 'docker rm --force "$name" >/dev/null 2>&1; docker volume rm "$state" >/dev/null 2>&1' EXIT
docker run --rm "${locked[@]}" "${mounts[@]}" "${keys[@]}" "$image" config check

docker run --detach --name "$name" --publish 127.0.0.1:8765:8765 \
    "${locked[@]}" "${mounts[@]}" "${keys[@]}" "$image" >/dev/null
# Not `docker logs | grep --quiet`: grep's early exit fails the pipe under pipefail.
logged() { grep --quiet --fixed-strings "$1" <<<"$(docker logs "$name" 2>&1)"; }
fail() {
    printf 'smoke test: %s; the hub'"'"'s log:\n' "$1" >&2
    docker logs "$name" >&2 2>&1
    exit 1
}
for _ in $(seq 60); do
    logged "nodes connect to" && break
    [[ $(docker inspect --format '{{.State.Running}}' "$name") == true ]] || fail "the hub stopped"
    sleep 1
done
logged "nodes connect to" || fail "the hub didn't start in 60 s"

invite=$(docker exec "$name" felix invite) || fail "no invite"
code=$(awk '/felix-node join/ {print $4}' <<<"$invite")

# A node from the image's own Python: joins, says hello with its token, and stays.
docker run --rm --network host --entrypoint python "$image" -c '
import asyncio
import json
import sys

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

HELLO = json.dumps({"type": "hello", "node": "smoke", "capabilities": []})


def knock(token):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return connect("ws://127.0.0.1:8765", additional_headers=headers, subprotocols=["felix.v1"])


async def main(code):
    async with knock(code) as hub:
        await hub.send(HELLO)
        token = json.loads(await hub.recv())["token"]
    async with knock(token) as hub:
        await hub.send(HELLO)
        await asyncio.sleep(1)  # a hub that refused would close by now
        await (await hub.ping())  # the pong: the connection is alive
    try:
        async with knock(None):
            sys.exit("a node without a token got in")
    except InvalidStatus as error:
        assert error.response.status_code == 401, error


asyncio.run(main(sys.argv[1]))
' "$code"

# A browser gets the dashboard's page from the same port.
docker run --rm --network host --entrypoint python "$image" -c '
from urllib.request import urlopen

assert b"<div id=\"root\">" in urlopen("http://127.0.0.1:8765/").read(), "no dashboard"
' || fail "no dashboard's page"

docker stop --time 5 "$name" >/dev/null
for line in "smoke joined" "smoke connected" "smoke disconnected" "refused"; do
    logged "$line" || fail "no \"$line\""
done
echo "smoke test: ok"
