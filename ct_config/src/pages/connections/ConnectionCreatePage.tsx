import { useNavigate } from 'react-router-dom';
import { ConnectionForm } from '../../components/connections/ConnectionForm';
import { useCreateConnection } from '../../hooks/useConnections';

export function ConnectionCreatePage() {
  const navigate = useNavigate();
  const create = useCreateConnection();
  return (
    <ConnectionForm
      submitting={create.isPending}
      onSubmit={(payload) =>
        create.mutate(payload, {
          onSuccess: () => navigate('/connections'),
          onError: (e) => alert(String(e)),
        })
      }
    />
  );
}
