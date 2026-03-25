import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { DataTable } from '../../components/common/DataTable';
import type { Column } from '../../components/common/DataTable';
import { useTags } from '../../hooks/useTags';
import { TAG_COLORS } from '../../lib/constants';
import type { Tag } from '../../types/tag';

export function TagListPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useTags();
  const tags = data?.data ?? [];

  const columns: Column<Tag>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (t) => (
        <span style={{ fontWeight: 600, color: 'var(--c-text)' }}>{t.name}</span>
      ),
    },
    {
      key: 'color',
      header: 'Color',
      render: (t) => {
        const colors = TAG_COLORS[t.color];
        return (
          <span className="inline-flex items-center" style={{ gap: 6 }}>
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: colors?.dot || '#999' }} />
            <span style={{ color: 'var(--c-text-secondary)', textTransform: 'capitalize' }}>{t.color}</span>
          </span>
        );
      },
    },
    {
      key: 'description',
      header: 'Description',
      render: (t) => (
        <span style={{ color: 'var(--c-text-muted)', maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {t.description || '--'}
        </span>
      ),
    },
    {
      key: 'created_at',
      header: 'Created',
      render: (t) => (
        <span style={{ color: 'var(--c-text-muted)' }}>
          {new Date(t.created_at).toLocaleDateString()}
        </span>
      ),
    },
  ];

  return (
    <div>
      <PageHeader
        title="Tags"
        description="Organize metrics with color-coded categories."
        actions={
          <Button onClick={() => navigate('/tags/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Tag
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={tags}
        keyExtractor={(t) => t.id}
        onRowClick={(t) => navigate(`/tags/${t.id}`)}
        loading={isLoading}
        emptyTitle="No tags"
        emptyDescription="Get started by creating your first tag."
        emptyAction={
          <Button onClick={() => navigate('/tags/new')}>
            <Plus style={{ width: 15, height: 15 }} />
            Create Tag
          </Button>
        }
      />
    </div>
  );
}
