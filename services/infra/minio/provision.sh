#!/bin/sh
set -eu
# Fresh, disposable stack only. Credentials supplied through environment.
[ "${E2E_MOCK_CONFIRM:-}" = disposable ]
[ "${#MOCK_STAGING_PASSWORD}" -ge 32 ]
[ "${#MOCK_DOWNLOAD_PASSWORD}" -ge 32 ]
[ "$MOCK_STAGING_PASSWORD" != "$MOCK_DOWNLOAD_PASSWORD" ]
export MC_HOST_local="http://ai_bootstrap:${S3_SECRET_KEY}@minio:9000"
mc --config-dir /tmp/mc ready local >/dev/null
# Unique project; reject existing users/policies rather than rotating them.
for user in mock-staging mock-download; do
    if mc --config-dir /tmp/mc admin user info local "$user" >/dev/null 2>&1; then
        echo "Storage principal already exists; refusing to replace" >&2
        exit 1
    fi
done
for policy in mock-staging mock-download; do
    if mc --config-dir /tmp/mc admin policy info local "$policy" >/dev/null 2>&1; then
        echo "Storage policy already exists; refusing to replace" >&2
        exit 1
    fi
done
mc --config-dir /tmp/mc admin policy create local mock-staging /policies/staging-policy.json >/dev/null
mc --config-dir /tmp/mc admin policy create local mock-download /policies/download-policy.json >/dev/null
mc --config-dir /tmp/mc admin user add local mock-staging "$MOCK_STAGING_PASSWORD" >/dev/null
mc --config-dir /tmp/mc admin user add local mock-download "$MOCK_DOWNLOAD_PASSWORD" >/dev/null
mc --config-dir /tmp/mc admin policy attach local mock-staging --user mock-staging >/dev/null
mc --config-dir /tmp/mc admin policy attach local mock-download --user mock-download >/dev/null
echo "Scoped storage principals created"
