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

bedhost can record what goes wrong and take notes from users, with [telltale](https://github.com/databio/telltale). It is off unless `TELLTALE_DB_URL` is set. Nothing in `deployment/` sets it yet.

| Env var | Meaning |
|---|---|
| `TELLTALE_DB_URL` | The database telltale keeps its own tables in, such as `postgresql+psycopg://user:password@host/bedbase`. In Postgres the tables go in a schema named `telltale`, which it creates the first time the server starts, so the user needs permission to create a schema. It never touches bbconf's tables |
| `TELLTALE_TRUSTED_ISSUER` | `https://lab.databio.org`, so the lab portal can read what came in. Without this or a key, nobody can |
| `TELLTALE_ADMIN_KEY` | A key that reads and edits the data at `/v1/_telltale`, 16 characters or more. The portal does not need one |
| `TELLTALE_ENV` | `production`, `dev` or `local`: the label stored with each record |
| `TELLTALE_PROXY_HOPS` | Trusted proxies in front of the API, so the per-sender limits see each caller |
| `TELLTALE_OPEN_INTAKE` | `true` by default here. `false` stops notes and browser error reports, and still records errors |

BEDbase has no sign-in, so anyone may send a note: through the website's Send feedback button, `POST /v1/feedback`, or the MCP `send_feedback` tool. Together they can send 40 a day. The other settings are in [telltale's configuration reference](https://github.com/databio/telltale/blob/main/docs/reference/configuration.md).

The package is copied into `bedhost/vendor/telltale` and `ui/src/vendor/telltale` by telltale's `scripts/vendor.sh`; never edit those copies. BEDbase's own side is `bedhost/tt.py` and `ui/src/telltale.ts`.
