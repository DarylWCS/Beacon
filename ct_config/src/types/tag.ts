export type TagColor = 'blue' | 'green' | 'red' | 'yellow' | 'purple' | 'orange' | 'teal' | 'pink';

export interface Tag {
  id: string;
  name: string;
  color: TagColor;
  description: string;
  created_at: string;
  updated_at: string | null;
}

export interface TagCreate {
  name: string;
  color: TagColor;
  description?: string;
}

export interface TagUpdate {
  name?: string;
  color?: TagColor;
  description?: string;
}
