#!/usr/bin/env bash
# Validate a production .env before a deploy, and refuse the ones that are not.
#
#   ./scripts/check_env.sh
#   ./scripts/check_env.sh deploy/prod.env
#
# Every check exists because of a specific way this stack fails:
#
#   * a development password or the development CA in front of real users;
#   * a placeholder hostname that makes every verification and reset link point at
#     northstar.example;
#   * mail configured as `none`, so nobody can verify an address or reset a password and
#     the failure surfaces as "the app is broken" rather than "mail is off";
#   * neither a tunnel token nor an ACME address, which means no public TLS at all;
#   * Grafana left on its default admin password.
#
# Values are read, never sourced: a .env may legitimately contain characters that are not
# valid shell, and executing it would be a bug in the tool rather than a check.
set -euo pipefail

ENV_FILE="${1:-.env}"

if [[ ! -f "$ENV_FILE" ]]; then
	printf 'no such env file: %s\n' "$ENV_FILE" >&2
	exit 2
fi

get() {
	# First match wins, matching how docker compose resolves the file.
	sed -n "s/^$1=//p" "$ENV_FILE" | head -1
}

FAILURES=0
WARNINGS=0
fail() {
	printf 'FAIL  %s\n' "$*"
	FAILURES=$((FAILURES + 1))
}
warn() {
	printf 'WARN  %s\n' "$*"
	WARNINGS=$((WARNINGS + 1))
}
pass() { printf 'ok    %s\n' "$*"; }

ENVIRONMENT="$(get ENVIRONMENT)"
PUBLIC_HOSTNAME="$(get PUBLIC_HOSTNAME)"
APP_PUBLIC_URL="$(get APP_PUBLIC_URL)"
POSTGRES_PASSWORD="$(get POSTGRES_PASSWORD)"
GRAFANA_ADMIN_PASSWORD="$(get GRAFANA_ADMIN_PASSWORD)"
MAIL_PROVIDER="$(get MAIL_PROVIDER)"
MAIL_FROM_ADDRESS="$(get MAIL_FROM_ADDRESS)"
RESEND_API_KEY="$(get RESEND_API_KEY)"
TUNNEL_TOKEN="$(get TUNNEL_TOKEN)"
ACME_EMAIL="$(get ACME_EMAIL)"
BACKUP_REMOTE="$(get BACKUP_REMOTE)"

# A password or key on this list is a known default, not a secret, and every scanner on
# the internet tries it first.
is_known_weak() {
	case "$1" in
		"" | "admin" | "password" | "changeme" | "change-me" | "secret" | "postgres" | "local_dev_only_password")
			return 0
			;;
	esac
	return 1
}

is_placeholder_host() {
	case "$1" in
		"northstar.example" | "example.com" | "localhost" | "localhost:8443" | "127.0.0.1")
			return 0
			;;
	esac
	return 1
}

printf 'Validating %s\n\n' "$ENV_FILE"

if [[ "$ENVIRONMENT" == "production" ]]; then
	pass "ENVIRONMENT is production"
else
	# Everything below is written for a live host. In development the local values are
	# correct, so this is a warning rather than a wall.
	warn "ENVIRONMENT is '${ENVIRONMENT:-unset}', not production: local values are acceptable here"
fi

if [[ -z "$PUBLIC_HOSTNAME" ]]; then
	fail "PUBLIC_HOSTNAME is unset (required by docker-compose.prod.yml)"
else
	case "$PUBLIC_HOSTNAME" in
		*://*) fail "PUBLIC_HOSTNAME must be bare (no scheme): '$PUBLIC_HOSTNAME'" ;;
		*:*) fail "PUBLIC_HOSTNAME must not include a port: '$PUBLIC_HOSTNAME'" ;;
	esac
	if is_placeholder_host "$PUBLIC_HOSTNAME"; then
		fail "PUBLIC_HOSTNAME is a placeholder: '$PUBLIC_HOSTNAME'"
	else
		case "$PUBLIC_HOSTNAME" in
			*.*) pass "PUBLIC_HOSTNAME is $PUBLIC_HOSTNAME" ;;
			*) fail "PUBLIC_HOSTNAME has no dot, so it cannot be a public DNS name" ;;
		esac
	fi
fi

if [[ -z "$APP_PUBLIC_URL" ]]; then
	fail "APP_PUBLIC_URL is unset: verification and reset links cannot be built"
else
	case "$APP_PUBLIC_URL" in
		https://*) pass "APP_PUBLIC_URL is https" ;;
		http://*) fail "APP_PUBLIC_URL is plaintext: '$APP_PUBLIC_URL'" ;;
		*) fail "APP_PUBLIC_URL must be an absolute https URL: '$APP_PUBLIC_URL'" ;;
	esac
	if [[ -n "$PUBLIC_HOSTNAME" && "$APP_PUBLIC_URL" != *"$PUBLIC_HOSTNAME"* ]]; then
		fail "APP_PUBLIC_URL does not point at PUBLIC_HOSTNAME ($PUBLIC_HOSTNAME)"
	fi
fi

if is_known_weak "$POSTGRES_PASSWORD"; then
	fail "POSTGRES_PASSWORD is empty or a known default"
elif [[ ${#POSTGRES_PASSWORD} -lt 16 ]]; then
	fail "POSTGRES_PASSWORD is shorter than 16 characters"
else
	pass "POSTGRES_PASSWORD is set and ${#POSTGRES_PASSWORD} characters long"
fi

if is_known_weak "$GRAFANA_ADMIN_PASSWORD"; then
	fail "GRAFANA_ADMIN_PASSWORD is empty, 'admin', or a known default"
elif [[ ${#GRAFANA_ADMIN_PASSWORD} -lt 16 ]]; then
	fail "GRAFANA_ADMIN_PASSWORD is shorter than 16 characters"
else
	pass "GRAFANA_ADMIN_PASSWORD is set and ${#GRAFANA_ADMIN_PASSWORD} characters long"
fi

if [[ -z "$MAIL_PROVIDER" ]]; then
	fail "MAIL_PROVIDER is unset: nobody can verify an address or reset a password"
elif [[ "$MAIL_PROVIDER" == "none" ]]; then
	fail "MAIL_PROVIDER is 'none': signup and recovery are impossible in production"
else
	pass "MAIL_PROVIDER is $MAIL_PROVIDER"
	if [[ "$MAIL_PROVIDER" == "resend" ]]; then
		if [[ -z "$RESEND_API_KEY" ]]; then
			fail "RESEND_API_KEY is unset (MAIL_PROVIDER=resend)"
		elif [[ "$RESEND_API_KEY" != re_* ]]; then
			fail "RESEND_API_KEY does not look like a Resend key (expected 're_...')"
		else
			pass "RESEND_API_KEY is set"
		fi
	fi
	if [[ -z "$MAIL_FROM_ADDRESS" ]]; then
		fail "MAIL_FROM_ADDRESS is unset"
	elif [[ "$MAIL_FROM_ADDRESS" != *@* ]]; then
		fail "MAIL_FROM_ADDRESS is not an address: '$MAIL_FROM_ADDRESS'"
	elif [[ -n "$PUBLIC_HOSTNAME" && "$MAIL_FROM_ADDRESS" != *"$PUBLIC_HOSTNAME" ]]; then
		warn "MAIL_FROM_ADDRESS domain is not PUBLIC_HOSTNAME; verify the sending domain with your mail provider"
	else
		pass "MAIL_FROM_ADDRESS is $MAIL_FROM_ADDRESS"
	fi
fi

if [[ -n "$TUNNEL_TOKEN" && -n "$ACME_EMAIL" ]]; then
	warn "both TUNNEL_TOKEN and ACME_EMAIL are set; only one front door is used"
elif [[ -z "$TUNNEL_TOKEN" && -z "$ACME_EMAIL" ]]; then
	fail "neither TUNNEL_TOKEN nor ACME_EMAIL is set: the platform has no public TLS"
else
	pass "exactly one public front door is configured"
fi

if [[ -z "$BACKUP_REMOTE" ]]; then
	warn "BACKUP_REMOTE is unset: dumps stay on the host they protect"
else
	pass "BACKUP_REMOTE is $BACKUP_REMOTE"
fi

# Point-in-time recovery is only useful as a set: a bucket with no key, or a key with no
# bucket, is a restore that cannot be performed at the moment it is needed.
if [[ -n "$(get PITR_BUCKET)" ]]; then
	missing_pitr=0
	for name in PITR_BUCKET PITR_ENDPOINT PITR_ACCESS_KEY PITR_SECRET_KEY; do
		if [[ -z "$(get "$name")" ]]; then
			fail "$name is unset (all four PITR_* values are required by docker-compose.hardening.yml)"
			missing_pitr=1
		fi
	done
	[[ "$missing_pitr" -eq 0 ]] && pass "PITR_* is complete"
fi

printf '\n'
if [[ "$FAILURES" -gt 0 ]]; then
	printf '%d blocking problem(s), %d warning(s)\n' "$FAILURES" "$WARNINGS"
	exit 1
fi
printf 'ready: 0 blocking problems, %d warning(s)\n' "$WARNINGS"