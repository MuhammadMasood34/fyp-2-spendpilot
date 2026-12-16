"use client";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/overlay";
import { useToast } from "@/components/ui/toast";
import { useCreateProject } from "@/lib/queries";
import { ProjectForm } from "./project-form";

type Props = { open: boolean; onClose: () => void };

export const NewProjectDialog = ({ open, onClose }: Props) => (
  <Dialog open={open} onClose={onClose} title="New project">
    <Form onClose={onClose} />
  </Dialog>
);

function Form({ onClose }: { onClose: () => void }) {
  const create = useCreateProject();
  const say = useToast();
  return (
    <ProjectForm
      action="Add project"
      save={async (values) => {
        const project = await create.mutateAsync(values);
        say(`Added ${project.name}`);
        onClose();
      }}
    >
      <Button onClick={onClose}>Cancel</Button>
    </ProjectForm>
  );
}
