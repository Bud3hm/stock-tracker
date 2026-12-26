#!/bin/bash
# يختبر db/decision_ledger.sql على PostgreSQL محلي مؤقت (يحتاج root). لا يتصل بالإنتاج.
B=/usr/lib/postgresql/16/bin; D=$(mktemp -d); R=$(dirname "$0")/../db; chown postgres "$D"
su postgres -c "$B/initdb -D $D/d -A trust -E UTF8 >/dev/null && $B/pg_ctl -D $D/d -o '-p 5498 -k $D -c listen_addresses=' -w start >/dev/null" || exit 1
P="psql -h $D -p 5498 -U postgres -v ON_ERROR_STOP=1 -qtA"
$P <<'Q'
create role anon; create role authenticated; create role service_role bypassrls;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
create table stocks(id bigint primary key); insert into stocks values (1),(2);
Q
for f in score_snapshots decision_ledger decision_ledger; do $P -f "$R/$f.sql" 2>/dev/null || echo "FAIL $f"; done
bad=0
check(){ # الاسم | الدور | المتوقع (ok أو denied) | الأمر
  out=$($P -c "set role $2" -c "$4" 2>&1) && got=ok || got=denied
  [ "$got" = "$3" ] && echo "✓ $1" || { echo "✗ $1: $got $out"; bad=1; }; }
H="encode(sha256('[]'::bytea),'hex')"
L="insert into decision_ledger(run_id,stock_id,decision_date,code_version,record,statements_hash,checks_hash,metrics_hash) values ('r1',1,'2026-12-27','abc','{}',$H,$H,$H)"
check "service adds input" service_role ok "insert into decision_inputs(hash,kind,content) values ($H,'checks','[]')"
check "same input again is ignored" service_role ok "insert into decision_inputs(hash,kind,content) values ($H,'checks','[]') on conflict (hash) do nothing"
check "wrong hash" service_role denied "insert into decision_inputs(hash,kind,content) values ('x','checks','[]')"
check "service adds decision" service_role ok "$L"
check "same run twice" service_role denied "$L"
check "fake time" service_role denied "insert into decision_inputs(hash,kind,content,recorded_at) values ($H,'checks','[]','2020-01-01')"
for role in service_role postgres; do for t in decision_ledger decision_inputs score_snapshots; do
  check "$role deletes $t" $role denied "delete from $t"
  check "$role truncates $t" $role denied "truncate $t cascade"; done
  check "$role edits decision" $role denied "update decision_ledger set record='{\"a\":1}'"
  check "$role edits input" $role denied "update decision_inputs set content='[]'"
  check "$role edits score" $role denied "update score_snapshots set price=1"; done
for role in anon authenticated; do for t in decision_ledger decision_inputs; do
  check "$role reads $t" $role denied "select 1 from $t"; done; check "$role writes" $role denied "$L"; done
su postgres -c "$B/pg_ctl -D $D/d -m fast stop >/dev/null"; exit $bad
