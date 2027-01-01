---
title: Use Sjöbod with an AI assistant
---

# Use Sjöbod with an AI assistant

An assistant that can run Python, such as Claude Code, can find a table, read it, create one, write rows and tell where a
table came from. It needs two things from you: the guide that says how, and an account.

The guide teaches the assistant, and the grants decide. The catalog checks its requests as it checks anybody's, so an
assistant that gets something wrong is refused like a person who does.

## Give it the guide

The guide is one file, [`skills/sjobod/SKILL.md`](https://github.com/AI-Riksarkivet/sjobod/blob/main/skills/sjobod/SKILL.md), in
the [Agent Skills](https://agentskills.io) format. For Claude Code, put it among your own skills:

```bash
mkdir -p ~/.claude/skills/sjobod
curl -fsSL -o ~/.claude/skills/sjobod/SKILL.md \
  https://raw.githubusercontent.com/AI-Riksarkivet/sjobod/main/skills/sjobod/SKILL.md
```

Claude reads it by itself when a task is about the lakehouse. Give any other assistant the same file where it keeps its
instructions. Its code runs in Sjöbod's test suite against a real catalog, top to bottom.

## Give it an account

The guide expects two environment variables, `SJOBOD_CATALOG_URL` and `SJOBOD_TOKEN_FILE`.

**On your own computer**, open a warehouse in [the console](console.md), press **Copy token** on its **Connect** tab, and put
the token in a file only you can read:

```bash
(umask 077; cat > ~/.sjobod-token)    # paste, then Ctrl-D
export SJOBOD_CATALOG_URL=https://<host>/api/catalog SJOBOD_TOKEN_FILE=~/.sjobod-token
```

The assistant then acts as you: it can do what you can, and the history names you. That ends when the token expires.

An assistant somebody else runs must not have your token. Give its own account a [permit](agents.md) instead.

**For an assistant that runs on its own**, use an identity of its own: a Kubernetes ServiceAccount, whose projected token is
the file. The token is projected for the audience `sjobod-catalog` and may live for an hour at most; longer ones are refused:

```yaml
volumes:
  - name: sjobod-token
    projected:
      sources:
        - serviceAccountToken: { path: token, audience: sjobod-catalog, expirationSeconds: 600 }
```

Read the file again for each request, since Kubernetes replaces the token in it. Give the account `reader` on what it may read and `writer` only on the namespace it writes in
([what each grant allows](../architecture/catalog.md#the-authorization-model-openfga)). The history then names the assistant,
and you take its access back without touching anybody else's.

## Under a permit

An assistant with an account of its own can work for you under a [permit](agents.md). Put the permit's id beside the account's
token:

```bash
export SJOBOD_PERMIT=<the permit's id>
```

The guide then sends it with every request. It tells the assistant to ask what the permit covers before it starts, to stop when
the permit has ended, and never to ask for your own token.

## Run agents on a platform

An agent runtime on Kubernetes (Agent Substrate, kagent) or a tool server (MCP) is a client like any other, and Sjöbod depends
on none. [kagent has been tried](#kagent). What matters is which identity reaches the catalog:

- **One ServiceAccount for each agent.** The history names each, and each has grants of its own. This is the way to start.
- **Several agents behind one account**, in shared pods or behind one tool server. The catalog sees one account: it can
  neither tell the agents apart nor give them different rights.
- **A runtime that signs each agent in by itself.** Its issuer is added under `auth.oidc.providers`. Each token must be
  recognisable as a machine's: its `sub` is its `client_id`, or a claim named in `clientMarker` says so. Otherwise the
  catalog takes the agent for a person. A token marked that way must also name its client in `client_id`, `azp` or `appid`, and
  always by the same name, since grants are given to that name.

An agent acts with its account's rights, whoever asked it to work. The header `x-lance-originator` can name that person in
the history. It is a hint that nobody checks, and it gives no rights. An agent that presents a
[permit](agents.md) acts for the person who gave it, whom the history then names.

### kagent

An agent of kagent 0.10.8 has read a table and added a row under a permit, on a test cluster with a small model of its own, and
was refused a table the permit did not name and everything after the permit had ended. What it took:

- **A small tool server beside the agent**, in the same pod and reachable from there alone. It holds the mounted token and sends
  it with each request. kagent sends only fixed headers by itself, and a token that is replaced every few minutes is none.
- **The permit's id, in one of two ways.** With `allowedHeaders: [x-lance-permit]` the agent passes on the header of whoever
  calls it, so each person brings a permit of their own. That works when the agent's own Service is called: kagent's controller
  drops the header. Or a fixed header names one permit for everybody who talks to the agent.
- **Fewer rights for kagent.** Its chart gives its controller rights over the whole cluster, Secrets included. Name the
  namespaces it needs in `rbac.namespaces`.

In kagent 1.x an agent is no longer a pod with a ServiceAccount, and the token it signs in with names no client, so it does not
fit the rules above. That line was read, not tried.

## Ask it something

- "Which tables hold orders, and how many rows are in each?"
- "Make a table of totals per day beside the orders table."
- "What was `sales$totals` made from, and who wrote it last?"

It writes only what you ask for, names the run and the tables it read, and tells you when a grant is missing.
