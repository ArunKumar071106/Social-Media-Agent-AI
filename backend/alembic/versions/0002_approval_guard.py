"""Approval guard: the database refuses to publish anything a human has not approved."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The hash is always derived here, so application code cannot supply a wrong one.
    # jsonb has a canonical text form, which makes it stable to hash.
    op.execute(
        """
        CREATE FUNCTION guard_variant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          NEW.content_hash := encode(sha256(convert_to(
            NEW.platform || E'\\n' || NEW.content::text || E'\\n' || NEW.media::text, 'UTF8')), 'hex');
          IF NEW.status IN ('approved', 'scheduled', 'publishing', 'published') AND NOT EXISTS (
            SELECT 1 FROM approvals a
            WHERE a.variant_id = NEW.id AND a.content_hash = NEW.content_hash AND a.revoked_at IS NULL
          ) THEN
            RAISE EXCEPTION 'variant % has no valid human approval for this exact content', NEW.id
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER variant_guard BEFORE INSERT OR UPDATE ON content_variants "
        "FOR EACH ROW EXECUTE FUNCTION guard_variant()"
    )
    # An approval can be revoked, but never repointed at other content or brought back.
    op.execute(
        """
        CREATE FUNCTION guard_approval() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF (NEW.variant_id, NEW.content_hash, NEW.approved_by, NEW.created_at)
             IS DISTINCT FROM (OLD.variant_id, OLD.content_hash, OLD.approved_by, OLD.created_at)
             OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL) THEN
            RAISE EXCEPTION 'approvals can only be revoked' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER approval_guard BEFORE UPDATE ON approvals FOR EACH ROW EXECUTE FUNCTION guard_approval()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER approval_guard ON approvals")
    op.execute("DROP TRIGGER variant_guard ON content_variants")
    op.execute("DROP FUNCTION guard_approval()")
    op.execute("DROP FUNCTION guard_variant()")
