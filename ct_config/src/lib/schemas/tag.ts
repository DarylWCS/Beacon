import { z } from 'zod';

export const tagSchema = z.object({
  name: z.string().min(1, 'Name is required').max(50),
  color: z.enum(['blue', 'green', 'red', 'yellow', 'purple', 'orange', 'teal', 'pink']),
  description: z.string().max(200).optional().default(''),
});

export type TagFormValues = z.infer<typeof tagSchema>;
