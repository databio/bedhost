# Deploying bedbase.org

This repository deploys the API for bedbase. It will run these services:

1. production API: https://api.bedbase.org/
2. dev API: https://api-dev.bedbase.org/

This repo will deploy a new service by following these steps:

1. Build an image by packaging the bedhost image (from dockerhub) with the bbconf file in this repository.
2. Push that image to AWS.
3. Deploy it to yeti cluster with aws task def.

## Build the container

Here we use the `databio/bedhost` container on dockerhub, and just add the configuration file in this repo to it, so build is super fast.

```
docker build -t databio/bedhost-configured -f deployment/Dockerfiles/primary.Dockerfile .
```

Or for dev:

```
docker build -t databio/bedhost-configured-dev -f deployment/Dockerfiles/dev1.Dockerfile .
```

## Run it locally to test

First, source the .env file to set env vars in the calling environment.
Then, use `--env-file` to pass those env vars through to the container

```
source environment/production.env
docker run --rm --network="host" \
  --env-file environment/docker.env \
  databio/bedhost-configured-dev
```

Here's another example for running the container:

```
docker run --rm --init -p 8000:8000 --name bedstat-rest-server \
  --network="host" \
  --volume "$(pwd)/deployment/config/api.bedbase.org.yaml:/bedbase.yaml" \
  --env-file environment/docker.env \
  --env BEDBASE_CONFIG=/bedbase.yaml \
  databio/bedhost  uvicorn bedhost.main:app --reload
```

## Building the Amazon-tagged version

You could build and push to ECR like this if you need it... but the github action will do this for you.

Authenticate with AWS ECR:
```
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin 235728444054.dkr.ecr.us-east-1.amazonaws.com
```

Build/tag/push image:
```
docker build -t 235728444054.dkr.ecr.us-east-1.amazonaws.com/bedhost -f deployment/Dockerfiles/primary.Dockerfile .
docker push 235728444054.dkr.ecr.us-east-1.amazonaws.com/bedhost
```

## Feedback and error reports

bedhost records errors, slow requests and dead ends, and takes notes from users, with [telltale](https://github.com/databio/telltale). It is off unless `TELLTALE_DB_URL` is set. Production has it on: the settings are in `deployment/task_defs/port81.json`.

The records are in one SQLite file, `/var/lib/telltale/telltale.db` in the container, on the Docker volume `bedhost-telltale` on the host. They are not in BEDbase's database, so telltale still works when that database is down, and adds nothing to its load. The file outlives a deploy, but it is not backed up. If telltale cannot open or write its file, bedhost answers requests as usual. New records wait in memory and are written when the file works again, but after about 15 minutes of failed tries they are dropped.

| Setting | In production | Meaning |
|---|---|---|
| `TELLTALE_DB_URL` | `sqlite:////var/lib/telltale/telltale.db` | Where the records go. Four slashes: an absolute path |
| `TELLTALE_ENV` | `production` | The label stored with each record |
| `TELLTALE_REPO` | `databio/bedhost` | Where the lab portal opens an issue |
| `TELLTALE_PROXY_HOPS` | `1` | Trusted proxies in front of the API, so that each caller is told apart |
| `TELLTALE_OPEN_INTAKE` | `true` | Anyone may send notes and browser error reports. `false` stops both, see below |
| `TELLTALE_SLOW_MS` | `1000` | A request that takes this many milliseconds or more is recorded as slow |
| `TELLTALE_MAX_EVENTS_PER_FP_MIN` | `300` | Most records a minute of one problem. All slow requests to one route count as one problem, whoever sends them |
| `TELLTALE_MAX_EVENTS_PER_DAY` | `25000` | Most records a day. Callers who are not signed in, so everybody on BEDbase, share a fifth: 5,000 of each kind |
| `TELLTALE_MAX_EVENTS_PER_CALLER_DAY` | `2500` | Most records a day for one address, of all kinds together |
| `TELLTALE_RETENTION_DAYS` | `30` | Older records are deleted. Notes are kept |
| `TELLTALE_TRUSTED_ISSUER` | `https://lab.databio.org` | The lab portal can read and edit the records. It needs no key |
| `TELLTALE_READ_KEY` | secret | A key that reads the records at `/v1/_telltale`, for when the portal is down. 16 characters or more |
| `TELLTALE_SECRET` | secret | Turns a caller's address into a code. With a fixed secret, the code stays the same all day, also after a restart |

The release label is bedhost's version, unless `TELLTALE_RELEASE` is set. The other settings are in [telltale's configuration reference](https://github.com/databio/telltale/blob/main/docs/reference/configuration.md).

### Read the records

In the browser: lab.databio.org, Telltale, BEDbase. From the command line, with the [`telltale` command](https://github.com/databio/telltale/blob/main/docs/reference/cli.md) 0.2.0 or newer and the read key in an environment variable:

```bash
# once
telltale remote add bedbase https://api.bedbase.org/v1/_telltale BEDBASE_TELLTALE_READ_KEY

# who made the slow requests between 15:20 and 15:50 (drop --by to see each request)
telltale events -r bedbase --kind slow_request --since 2026-12-24T15:20Z --until 2026-12-24T15:50Z --by address

# top clients by time spent today
telltale events -r bedbase --kind slow_request --since $(date -u +%F) --by client
```

Times are in UTC, and a request's time is when it ended. telltale never stores an address, only a code for it, and the code changes every day at 00:00 UTC. To find the real address, look up the same time and route in the web server's log.

### Notes from users

BEDbase has no sign-in, so anyone may send a note: through the website's Send feedback button, `POST /v1/feedback`, or the MCP `send_feedback` tool. Together they can send 40 a day.

To stop taking notes, set `TELLTALE_OPEN_INTAKE` to `false` and deploy. The button disappears from the website, and `POST /v1/feedback` answers 404. The website's own reports of script errors and failed requests stop too. The MCP tool is not offered. The server still records errors, slow requests and dead ends.

The package is copied into `bedhost/vendor/telltale` and `ui/src/vendor/telltale` by telltale's `scripts/vendor.sh`; never edit those copies. BEDbase's own side is `bedhost/tt.py` and `ui/src/telltale.ts`.
