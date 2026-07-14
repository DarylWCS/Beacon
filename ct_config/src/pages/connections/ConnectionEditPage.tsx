import { useParams, useNavigate } from 'react-router-dom';
import { ConnectionForm } from '../../components/connections/ConnectionForm';
import { useConnection, useUpdateConnection } from '../../hooks/useConnections';

export function ConnectionEditPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { data: conn, isLoading } = useConnection(id);
  const update = useUpdateConnection(id);
  if (isLoading || !conn) return <div className="p-6">Loading…</div>;
  return (
    <ConnectionForm
      initial={conn}
      submitting={update.isPending}
      onSubmit={(payload) =>
        update.mutate(
          { name: payload.name, description: payload.description, enabled: payload.enabled, fields: payload.fields },
          { onSuccess: () => navigate('/connections'), onError: (e) => alert(String(e)) },
        )
      }
    />
  );
}
