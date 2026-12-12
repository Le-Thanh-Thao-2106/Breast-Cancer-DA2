
create table if not exists breastcare_private.da4_handoffs (
    code_hash bytea primary key,
    account_id uuid not null references breastcare_private.accounts(id) on delete cascade,
    portal_token_hash bytea not null references breastcare_private.portal_sessions(token_hash) on delete cascade,
    challenge text not null,
    expires_at timestamptz not null
);

create index if not exists breastcare_da4_handoffs_expiry_idx
    on breastcare_private.da4_handoffs (expires_at);

alter table breastcare_private.da4_handoffs enable row level security;

revoke all on breastcare_private.da4_handoffs from public, anon, authenticated;
