-- OFFLINE migration. Apply with an administrative connection after a verified backup.
-- The Supabase CLI could not run on this Windows host (application-control policy).
begin;
set local search_path = precocerto, pg_catalog;
set local lock_timeout = '5s';
set local statement_timeout = '120s';

do $$ begin
  if exists(select 1 from insumos_utilizado iu
    join produtos p on p.id_produto=iu.id_produto
    join insumos i on i.id_insumos=iu.id_insumos where p.id_usuario<>i.id_usuario) then
    raise exception 'Cross-account recipe data requires manual reconciliation before migration';
  end if;
end $$;

alter table insumos add column version bigint not null default 0;
alter table produtos add column version bigint not null default 0;
alter table insumos_utilizado add column version bigint not null default 0;
alter table insumos_utilizado add column id_usuario integer;
update insumos_utilizado iu set id_usuario=p.id_usuario from produtos p where p.id_produto=iu.id_produto;
alter table insumos_utilizado alter column id_usuario set not null;
-- Expand/contract deployment: the previous backend omits this new column.
-- Invoker permissions + composite FKs still reject cross-account recipes.
create function recipe_owner_compatibility() returns trigger language plpgsql security invoker
 set search_path=pg_catalog as $$ begin
 if new.id_usuario is null then
   select p.id_usuario into new.id_usuario from precocerto.produtos p where p.id_produto=new.id_produto;
 end if;
 return new;
end $$;
revoke all on function recipe_owner_compatibility() from public;
create trigger recipe_owner_compatibility before insert on insumos_utilizado
 for each row execute function recipe_owner_compatibility();
alter table insumos_utilizado alter column quantidade type numeric(18,3);
alter table insumos alter column estoque type numeric(18,6);
alter table insumos add constraint insumos_owner_key unique(id_insumos,id_usuario);
alter table produtos add constraint produtos_owner_key unique(id_produto,id_usuario);
alter table insumos_utilizado add constraint receita_insumo_owner foreign key(id_insumos,id_usuario) references insumos(id_insumos,id_usuario);
alter table insumos_utilizado add constraint receita_produto_owner foreign key(id_produto,id_usuario) references produtos(id_produto,id_usuario);
alter table produtos add constraint custos_nao_negativos check(custo_total>=0 and sugestao>=0);
alter table usuario add constraint usuario_nome_valido check(length(trim(nome)) between 1 and 254);
alter table insumos add constraint insumos_nome_valido check(length(trim(nome)) between 1 and 254);
alter table produtos add constraint produtos_nome_valido check(length(trim(nome)) between 1 and 254);
-- NaN compares greater than finite numbers in PostgreSQL; reject it explicitly.
alter table usuario add constraint usuario_finito check(mao_obra::text not in ('NaN','Infinity','-Infinity'));
alter table insumos add constraint insumos_finitos check(custo_unitario::text not in ('NaN','Infinity','-Infinity') and estoque::text not in ('NaN','Infinity','-Infinity'));
alter table insumos add constraint estoque_unidade_inteiro check(unidade<>5 or estoque=trunc(estoque));
alter table produtos add constraint produtos_finitos check(margem_lucro::text not in ('NaN','Infinity','-Infinity') and custo_total::text not in ('NaN','Infinity','-Infinity') and sugestao::text not in ('NaN','Infinity','-Infinity') and preco::text not in ('NaN','Infinity','-Infinity') and lucro_unidade::text not in ('NaN','Infinity','-Infinity'));
alter table insumos_utilizado add constraint receita_finita check(quantidade::text not in ('NaN','Infinity','-Infinity') and (unidade<>5 or quantidade=trunc(quantidade)));

create table sessoes (
 token_hash char(64) primary key check(token_hash ~ '^[0-9a-f]{64}$'),
 id_usuario integer not null references usuario(id_usuario) on delete cascade,
 issued_at bigint not null, expires_at bigint not null, last_seen bigint not null,
 check(expires_at>issued_at and last_seen>=issued_at)
);
create index sessoes_usuario on sessoes(id_usuario);
create index sessoes_expiry on sessoes(expires_at);
create table security_limits (
 bucket_hash char(64) primary key check(bucket_hash ~ '^[0-9a-f]{64}$'),
 window_start bigint not null, attempts bigint not null check(attempts>0)
);
create index security_limits_expiry on security_limits(window_start);
create table operacoes (
 key_hash char(64) primary key check(key_hash ~ '^[0-9a-f]{64}$'),
 id_usuario integer not null references usuario(id_usuario) on delete cascade,
 fingerprint char(64) not null, created_at bigint not null
);
create index operacoes_expiry on operacoes(created_at);
create table password_resets (
 token_hash char(64) primary key check(token_hash ~ '^[0-9a-f]{64}$'),
 id_usuario integer not null references usuario(id_usuario) on delete cascade,
 expires_at bigint not null
);
create index resets_usuario on password_resets(id_usuario);
create index resets_expiry on password_resets(expires_at);
create table recovery_jobs (
 id bigint generated always as identity primary key,
 email varchar(254) not null, created_at bigint not null,
 processed_at bigint, attempts integer not null default 0 check(attempts between 0 and 3),
 locked_until bigint not null default 0
);
create index recovery_pending on recovery_jobs(locked_until,created_at) where processed_at is null;

do $$ begin
 if not exists(select 1 from pg_roles where rolname='precocerto_runtime') then
   create role precocerto_runtime nologin nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
 end if;
 if exists(select 1 from pg_roles where rolname='precocerto_runtime' and (rolsuper or rolbypassrls or rolcreatedb or rolcreaterole)) then
   raise exception 'Existing runtime role has excessive privileges';
 end if;
end $$;
revoke all on schema precocerto from public,anon,authenticated;
revoke all on all tables in schema precocerto from public,anon,authenticated;
revoke all on all sequences in schema precocerto from public,anon,authenticated;
grant usage on schema precocerto to precocerto_runtime;
grant select,insert,update,delete on all tables in schema precocerto to precocerto_runtime;
grant usage,select on all sequences in schema precocerto to precocerto_runtime;
grant execute on function recipe_owner_compatibility() to precocerto_runtime;
-- No default grants: future tables must receive an explicit policy and grant.

create function account_id() returns integer language sql stable security invoker
 set search_path=pg_catalog as $$ select nullif(current_setting('app.account_id',true),'')::integer $$;
revoke all on function account_id() from public;
grant execute on function account_id() to precocerto_runtime;

alter table usuario force row level security;
create policy usuario_read on usuario for select to precocerto_runtime
 using(id_usuario=account_id() or lower(email)=nullif(current_setting('app.auth_email',true),''));
create policy usuario_register on usuario for insert to precocerto_runtime
 with check(lower(email)=nullif(current_setting('app.auth_email',true),''));
create policy usuario_change on usuario for update to precocerto_runtime
 using(id_usuario=account_id()) with check(id_usuario=account_id());
-- No account DELETE policy: controlled erasure requires a reviewed retention procedure.

do $$ declare t text; begin
 foreach t in array array['insumos','produtos','insumos_utilizado','senhas_utilizadas','historico_custo_insumos','arquivos','operacoes'] loop
   execute format('alter table precocerto.%I enable row level security',t);
   execute format('alter table precocerto.%I force row level security',t);
   execute format('create policy owner_scope on precocerto.%I to precocerto_runtime using(id_usuario=precocerto.account_id()) with check(id_usuario=precocerto.account_id())',t);
 end loop;
end $$;
alter table sessoes enable row level security;
alter table sessoes force row level security;
create policy session_read on sessoes for select to precocerto_runtime using(id_usuario=account_id() or token_hash=nullif(current_setting('app.session_hash',true),''));
create policy session_insert on sessoes for insert to precocerto_runtime with check(id_usuario=account_id());
create policy session_update on sessoes for update to precocerto_runtime using(id_usuario=account_id()) with check(id_usuario=account_id());
create policy session_delete on sessoes for delete to precocerto_runtime using(id_usuario=account_id());
alter table password_resets enable row level security;
alter table password_resets force row level security;
create policy reset_read on password_resets for select to precocerto_runtime using(id_usuario=account_id() or token_hash=nullif(current_setting('app.reset_hash',true),''));
create policy reset_insert on password_resets for insert to precocerto_runtime with check(id_usuario=account_id());
create policy reset_delete on password_resets for delete to precocerto_runtime using(id_usuario=account_id());
alter table security_limits enable row level security;
alter table security_limits force row level security;
create policy private_limits on security_limits to precocerto_runtime using(true) with check(true);
alter table recovery_jobs enable row level security;
alter table recovery_jobs force row level security;
create policy private_queue on recovery_jobs to precocerto_runtime using(true) with check(true);
-- These shared tables remain inaccessible through Supabase anonymous/authenticated API roles.
commit;


