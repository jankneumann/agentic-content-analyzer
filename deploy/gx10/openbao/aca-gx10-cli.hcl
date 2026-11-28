# Operator CLI (profile gx10-cli): only the three values it sends, never the
# runtime secret it is copied from. BaoSettingsSource reads one KV v2 path.
path "secret/data/newsletter/gx10/cli" {
  capabilities = ["read"]
}
path "auth/token/lookup-self" {
  capabilities = ["read"]
}
path "auth/token/renew-self" {
  capabilities = ["update"]
}
