# Architecture decisions

| # | Decision | Status |
|---|---|---|
| [0001](0001-hub-and-nodes-are-roles.md) | Hub and nodes are roles | Accepted |
| [0002](0002-microkernel.md) | Microkernel: a small hub, everything else a plugin | Accepted |
| [0003](0003-ports-and-adapters.md) | Ports and adapters | Accepted |
| [0004](0004-commands-run-as-jobs.md) | Commands run as jobs, events report facts | Accepted |
| [0005](0005-streaming-voice-pipeline.md) | Streaming voice pipeline | Accepted |
| [0006](0006-agent-loop-over-commands.md) | Agent: a loop over commands, long work in the background | Accepted |
| [0007](0007-plugins-in-any-language.md) | Plugins in any language: one contract, three transports | Accepted |
| [0008](0008-providers-with-fallbacks.md) | Providers with fallbacks | Accepted |
| [0009](0009-config-as-typed-schema.md) | Config as a typed schema | Accepted |
| [0010](0010-python-core-in-uv-workspace.md) | Python core in a uv workspace | Accepted |
| [0011](0011-agpl-platform-apache-contracts.md) | AGPL for the platform, Apache-2.0 for its contracts | Accepted |
| [0012](0012-intents-by-meaning-agent-fallback.md) | Intents: match by meaning, fall back to the agent | Accepted |
| [0013](0013-plugins-return-data-hub-picks-words.md) | Plugins return data; the hub picks the words | Accepted |
| [0014](0014-roles-ship-as-container-images.md) | Roles ship as container images | Accepted |
| [0015](0015-nodes-join-with-an-invite.md) | Nodes join with an invite and keep their own token | Accepted |
| [0016](0016-wake-words-baked-and-rated-per-word.md) | Wake words baked and rated per word, on clean data | Proposed |
| [0017](0017-conversations-memory-per-node-and-follow-ups.md) | Conversations: a memory per node and follow-ups without the name | Proposed |
| [0018](0018-devices-behind-one-port-on-the-role-that-reaches-them.md) | Devices behind one port, on the role that reaches them | Proposed |
| [0019](0019-setup-flows-plugins-describe-steps-the-hub-drives-them.md) | Setup flows: plugins describe the steps, the hub drives them | Proposed |
| [0020](0020-music-one-skill-over-a-service-port.md) | Music: one skill over a service port, Spotify through its Web API | Proposed |
| [0021](0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md) | Remote access: hubs dial Felix Cloud, which passes TLS through | Proposed |
| [0022](0022-web-in-typescript-react-and-vite-beside-uv.md) | Web in TypeScript: React and Vite, beside the uv workspace | Proposed |

## Rules

1. A decision is worth a record if reverting it would touch many packages or plugins.
2. Copy [template.md](template.md) to `NNNN-topic.md` with the next number and add it to the table.
3. Change an accepted record only like this:

| Change | How |
|---|---|
| Typo, link, wording | Edit in place |
| Refinement, same decision | Add `- YYYY-MM-DD: …` under `## Updates` at the end |
| A different decision | Write a new record; set the old one's status to `Superseded by` with a link to it |

It's a refinement if someone who followed the old text still did the right thing.
