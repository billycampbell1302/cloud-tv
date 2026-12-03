#!/usr/bin/env bash
# Phase 0: can this server even reach the IPTV servers?
# A FAIL here means the provider is firewalling datacentre IPs and the whole
# plan won't work from the cloud.
set -u

HOSTS=("91.200.57.230:8080" "1b0ult394pp.x9hgs.co.uk:443")

echo "== TCP reachability =="
ok=1
for hp in "${HOSTS[@]}"; do
  h=${hp%:*}; p=${hp#*:}
  if timeout 6 bash -c "</dev/tcp/$h/$p" 2>/dev/null; then
    echo "OK   $hp reachable"
  else
    echo "FAIL $hp blocked/unreachable"
    ok=0
  fi
done

echo
echo "== stream server HTTP response =="
code=$(curl -sS -m 10 -o /dev/null -w "%{http_code}" "http://91.200.57.230:8080/" 2>/dev/null || echo "000")
echo "HTTP $code  (401/404/200 = server is answering = good; 000 = no answer)"

echo
if [ "$ok" = "1" ] && [ "$code" != "000" ]; then
  echo "RESULT: reachable — safe to continue to Phase 1."
else
  echo "RESULT: something is blocked — stop and review before building."
fi
