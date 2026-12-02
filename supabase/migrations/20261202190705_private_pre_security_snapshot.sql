begin;
set local lock_timeout='10s';
create schema precocerto_backup_20261202_security;
revoke all on schema precocerto_backup_20261202_security from public,anon,authenticated;
lock table precocerto.usuario,precocerto.insumos,precocerto.produtos,precocerto.insumos_utilizado,precocerto.senhas_utilizadas,precocerto.historico_custo_insumos,precocerto.arquivos in share mode;
create table precocerto_backup_20261202_security.manifest(table_name text primary key,row_count bigint,digest text,created_at timestamptz default now());
do $$ declare t text; n bigint; mismatch boolean; digest text; begin
foreach t in array array['usuario','insumos','produtos','insumos_utilizado','senhas_utilizadas','historico_custo_insumos','arquivos'] loop
 execute format('create table precocerto_backup_20261202_security.%I (like precocerto.%I including all)',t,t);
 execute format('insert into precocerto_backup_20261202_security.%I select * from precocerto.%I',t,t);
 execute format('select exists((select * from precocerto.%I except all select * from precocerto_backup_20261202_security.%I) union all (select * from precocerto_backup_20261202_security.%I except all select * from precocerto.%I))',t,t,t,t) into mismatch;
 if mismatch then raise exception 'Backup validation mismatch'; end if;
 execute format('select count(*),md5(coalesce(string_agg(to_jsonb(r)::text,E''\\n'' order by to_jsonb(r)::text),'''')) from precocerto_backup_20261202_security.%I r',t) into n,digest;
 insert into precocerto_backup_20261202_security.manifest(table_name,row_count,digest) values(t,n,digest);
 execute format('alter table precocerto_backup_20261202_security.%I enable row level security',t);
 execute format('alter table precocerto_backup_20261202_security.%I force row level security',t);
end loop;
end $$;
revoke all on all tables in schema precocerto_backup_20261202_security from public,anon,authenticated;
revoke all on all sequences in schema precocerto_backup_20261202_security from public,anon,authenticated;
alter table precocerto_backup_20261202_security.manifest enable row level security;
alter table precocerto_backup_20261202_security.manifest force row level security;
commit;
