#!/usr/bin/env bash
# Health-gated deploy with automatic rollback.
#
#   IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh
#   IMAGE_TAG=sha-abc1234 COMPOSE_PROD_EXTRA="-f docker-compose.cloudflare.yml" ./scripts/deploy.sh
#   IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh wallet-service order-service
#
# Why this exists. `docker compose up -d` returns as soon as containers are created, not
# when they work. On a single host that means a bad image is a live outage the moment the
# old container is replaced, and the way back is a person remembering the previous tag.
#
# The contract here is deliberately narrow:
#   * tags are immutable, so "rollback" means redeploying the tag that was in .env;
#   * a deploy that does not pass the health gate is rolled back before this script exits
#     non-zero, so a failed run does not leave a broken stack behind;
#   * the health check is the same edge probe the platform already exposes, not a
#     container-liveness check that would pass while the API is down.
#
# A local rebuild is allowed but never automatic: ALLOW_LOCAL_BUILD=1 rebuilds from the
# working tree, and because that produces the mutable `local` tag there is nothing to
# roll back to.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

COMPOSE_FILES=(-f docker-compose.yml -f docker-compose.prod.yml)
if [[ -n "${COMPOSE_PROD_EXTRA:-}" ]]; then
	# Word splitting is the point: the caller passes extra -f pairs.
	read -r -a extra_files <<<"$COMPOSE_PROD_EXTRA"
	COMPOSE_FILES+=("${extra_files[@]}")
fi
COMPOSE=(docker compose "${COMPOSE_FILES[@]}")

IMAGE_TAG="${IMAGE_TAG:-}"
ALLOW_LOCAL_BUILD="${ALLOW_LOCAL_BUILD:-0}"
WAIT_TIMEOUT="${WAIT_TIMEOUT:-180}"
SERVICES=("$@")
if [[ -z "${HEALTH_URL:-}" ]]; then
	HEALTH_URL="https://${PUBLIC_HOSTNAME:-localhost:8443}/health"
fi

log() { printf '[deploy] %s\n' "$*"; }
die() {
	printf '[deploy] %s\n' "$*" >&2
	exit 1
}

# macOS ships bash 3.2, which treats an empty array expansion as an unbound variable
# under `set -u`. Every up call goes through here so the no-argument form is one code
# path rather than a branch repeated at each call site.
compose_up() {
	if [[ ${#SERVICES[@]} -gt 0 ]]; then
		"$@" up -d --no-deps --wait --wait-timeout "$WAIT_TIMEOUT" "${SERVICES[@]}"
	else
		"$@" up -d --no-deps --wait --wait-timeout "$WAIT_TIMEOUT"
	fi
}

tag_in_env() {
	[[ -f .env ]] || return 0
	sed -n 's/^IMAGE_TAG=//p' .env | head -1
}

write_tag_to_env() {
	local value="$1"
	local tmp
	tmp="$(mktemp)"
	if grep -q '^IMAGE_TAG=' .env; then
		awk -v tag="$value" 'BEGIN { done = 0 }
			/^IMAGE_TAG=/ { print "IMAGE_TAG=" tag; done = 1; next }
			{ print }
			END { if (!done) print "IMAGE_TAG=" tag }' .env >"$tmp"
	else
		cat .env >"$tmp"
		printf 'IMAGE_TAG=%s\n' "$value" >>"$tmp"
	fi
	cat "$tmp" >.env
	rm -f "$tmp"
}

rollback() {
	local previous="${PREV_TAG:-}"
	log "rolling back"
	if [[ -z "$previous" || "$previous" == "local" ]]; then
		log "no immutable previous tag is recorded; leaving the failed stack up for inspection"
		return 1
	fi
	IMAGE_TAG="$previous" "${COMPOSE[@]}" pull --quiet >/dev/null 2>&1 || true
	if IMAGE_TAG="$previous" compose_up "${COMPOSE[@]}"; then
		log "rolled back to $previous"
		return 0
	fi
	log "rollback to $previous did not reach a healthy state"
	return 1
}

deploy() {
	command -v docker >/dev/null 2>&1 || die "docker is not installed"
	docker compose version >/dev/null 2>&1 || die "the compose v2 plugin is missing"
	[[ -f .env ]] || die ".env is missing: cp .env.example .env and fill it in"

	if [[ -z "$IMAGE_TAG" ]]; then
		[[ "$ALLOW_LOCAL_BUILD" == "1" ]] ||
			die "IMAGE_TAG is unset. Deploy a pushed tag (IMAGE_TAG=sha-abc1234) or set ALLOW_LOCAL_BUILD=1 to rebuild from the working tree."
		log "ALLOW_LOCAL_BUILD=1: rebuilding from the working tree (no rollback target)"
		if ! "${COMPOSE[@]}" build; then
			log "local build failed"
			return 1
		fi
	else
		log "deploying $IMAGE_TAG"
		# Every step is checked explicitly: deploy() runs inside `if !`, where errexit is
		# suppressed, so an unguarded failing command would fall through to the health gate
		# and report a deploy that never happened.
		if ! "${COMPOSE[@]}" pull --quiet; then
			log "could not pull $IMAGE_TAG"
			return 1
		fi
	fi

	if ! compose_up "${COMPOSE[@]}"; then
		log "compose up did not reach a running state"
		return 1
	fi

	local attempt code
	local attempts="${HEALTH_ATTEMPTS:-12}"
	local interval="${HEALTH_INTERVAL:-5}"
	for attempt in $(seq 1 "$attempts"); do
		code="$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 5 "$HEALTH_URL" 2>/dev/null || true)"
		if [[ "$code" == "200" ]]; then
			log "health gate passed: $HEALTH_URL"
			write_tag_to_env "$IMAGE_TAG"
			return 0
		fi
		log "health gate: attempt $attempt/$attempts (last status: ${code:-none})"
		sleep "$interval"
	done
	log "health gate failed after ${attempts} attempts: $HEALTH_URL"
	return 1
}

PREV_TAG="$(tag_in_env)"

if ! deploy; then
	rollback || true
	exit 1
fi

log "deployed ${IMAGE_TAG:-local build}"
if [[ -n "$IMAGE_TAG" ]]; then
	log "the previous tag was ${PREV_TAG:-<none recorded>}"
fi