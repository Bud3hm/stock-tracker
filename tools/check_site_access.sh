#!/bin/bash
# يختبر سياسات db/site_access.sql على PostgreSQL محلي مؤقت (يحتاج root). لا يتصل بالإنتاج.
B=/usr/lib/postgresql/16/bin; D=$(mktemp -d); chown postgres "$D"
su postgres -c "$B/initdb -D $D/d -A trust >/dev/null && $B/pg_ctl -D $D/d -o '-p 5499 -k $D -c listen_addresses=' -w start >/dev/null" || exit 1
P="psql -h $D -p 5499 -U postgres -v ON_ERROR_STOP=0 -qtA"
$P <<'Q'
create role anon; create role authenticated; create role service_role bypassrls;
create schema auth; grant usage on schema auth to authenticated, anon;
create table auth.users(id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.sub',true),'')::uuid $$;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
insert into auth.users select ('00000000-0000-0000-0000-00000000000'||i)::uuid from generate_series(1,4) i;
Q
$P -v ON_ERROR_STOP=1 -f $(dirname "$0")/../db/site_access.sql && $P -v ON_ERROR_STOP=1 -f $(dirname "$0")/../db/site_access.sql && echo "applied twice ok"
$P <<'Q'
insert into site_members values ('00000000-0000-0000-0000-000000000001','owner',true),('00000000-0000-0000-0000-000000000002','client',true),('00000000-0000-0000-0000-000000000003','owner',false);
set role service_role; insert into site_snapshots values ('2026-12-26','{}'); reset role;
Q
q(){ echo "$1: $($P -c "set role $2; set request.jwt.sub='$3'; $4" 2>&1 | head -1)"; }
U=00000000-0000-0000-0000-00000000000
q "owner reads (1)" authenticated ${U}1 "select count(*) from site_snapshots"
q "client (0)" authenticated ${U}2 "select count(*) from site_snapshots"
q "disabled owner (0)" authenticated ${U}3 "select count(*) from site_snapshots"
q "non member (0)" authenticated ${U}4 "select count(*) from site_snapshots"
q "no login (denied)" anon "" "select count(*) from site_snapshots"
q "client sees members (1=self)" authenticated ${U}2 "select count(*) from site_members"
q "self promote (denied)" authenticated ${U}2 "update site_members set role='owner'"
q "self insert (denied)" authenticated ${U}4 "insert into site_members values ('${U}4','owner')"
q "owner writes snapshot (denied)" authenticated ${U}1 "update site_snapshots set payload='{}'"
q "service delete (denied)" service_role "" "delete from site_snapshots"
su postgres -c "$B/pg_ctl -D $D/d -m fast stop >/dev/null"
