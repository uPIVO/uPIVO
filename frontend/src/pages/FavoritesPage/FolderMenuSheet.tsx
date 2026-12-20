import { Pencil, Trash2 } from 'lucide-react';
import { BottomSheet } from '@/components/BottomSheet/BottomSheet';
import { MoreMenuRow } from '@/components/ListRow/ListRow';

export interface FolderMenuSheetProps {
  open: boolean;
  folderName: string;
  onClose: () => void;
  onRename: () => void;
  onDelete: () => void;
}

export function FolderMenuSheet({
  open,
  folderName,
  onClose,
  onRename,
  onDelete,
}: FolderMenuSheetProps) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Меню папки"
      subtitle={folderName}
    >
      <div className="flex flex-col gap-2">
        <MoreMenuRow
          title="Переименовать папку"
          leftIcon={<Pencil className="size-[18px]" strokeWidth={1.8} />}
          onClick={() => {
            onClose();
            onRename();
          }}
        />
        <MoreMenuRow
          title="Удалить папку"
          subtitle="Материалы останутся в разделе «Без папки»"
          leftIcon={<Trash2 className="size-[18px]" strokeWidth={1.8} />}
          destructive
          onClick={() => {
            onClose();
            onDelete();
          }}
        />
      </div>
    </BottomSheet>
  );
}
