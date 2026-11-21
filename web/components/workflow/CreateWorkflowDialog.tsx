'use client';

import { useQuery } from '@tanstack/react-query';
import { useId, useState } from 'react';

import { adminApi } from '@/lib/api.admin';
import { LIMITS } from '@/lib/workflow/contract';
import { copyRouting } from '@/lib/workflow/copy.routing';
import { copyWorkflow } from '@/lib/workflow/copy.workflow';
import type { CreateFrom, TemplateSummary } from '@/lib/workflow/types';
import type { StarterSummary } from '@/lib/workflow/types.routing';

import { adminKeys } from '../admin/keys';
import { Button } from '../ui/Button';
import { Dialog, DialogContent } from '../ui/Dialog';
import { Input } from '../ui/Input';
import { NativeSelect } from '../ui/Select';
import { Textarea } from '../ui/Textarea';
import { StarterGallery, type GalleryChoice } from './StarterGallery';

const t = copyWorkflow.create;
const g = copyRouting.gallery;
const STARTER_PREFIX = 'starter:';

export interface CreateWorkflowDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  templates: TemplateSummary[];
  /** 预选的起点（"复制"行操作传入）。 */
  initialFrom?: CreateFrom;
  initialName?: string;
  loading?: boolean;
  onSubmit: (body: { name: string; description: string; from: CreateFrom }) => void | Promise<void>;
}

/** 卡片选中值：`blank | builtin | starter:<id>`；`null` = 正在复制某个已有流程。 */
function pickOf(from: CreateFrom | undefined): GalleryChoice | null {
  if (from === undefined || from === 'blank') return 'blank';
  if (from === 'builtin') return 'builtin';
  if ('starter' in from) return `${STARTER_PREFIX}${from.starter}`;
  return null;
}

function toFrom(pick: GalleryChoice | null, templateId: string): CreateFrom {
  if (pick === null) return { templateId };
  if (pick.startsWith(STARTER_PREFIX)) return { starter: pick.slice(STARTER_PREFIX.length) };
  return pick === 'builtin' ? 'builtin' : 'blank';
}

/** 新建 / 克隆对话框：名称 + 说明 + 起点（模板库卡片 | 复制已有流程）。 */
export function CreateWorkflowDialog(props: CreateWorkflowDialogProps) {
  const { open, onOpenChange, templates, initialFrom, initialName = '', loading = false, onSubmit } = props;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={t.title} className="p-5">
        {open ? (
          <CreateForm
            key={`${String(initialName)}-${JSON.stringify(initialFrom ?? 'blank')}`}
            templates={templates}
            initialFrom={initialFrom}
            initialName={initialName}
            loading={loading}
            onCancel={() => onOpenChange(false)}
            onSubmit={onSubmit}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

interface CreateFormProps {
  templates: TemplateSummary[];
  initialFrom?: CreateFrom;
  initialName: string;
  loading: boolean;
  onCancel: () => void;
  onSubmit: CreateWorkflowDialogProps['onSubmit'];
}

function useStarters(): { starters: StarterSummary[]; failed: boolean } {
  const query = useQuery({
    queryKey: adminKeys.workflowStarters,
    queryFn: () => adminApi.workflows.starters(),
    retry: false,
    staleTime: 5 * 60_000,
  });
  return { starters: query.data?.items ?? [], failed: query.isError };
}

function CreateForm({ templates, initialFrom, initialName, loading, onCancel, onSubmit }: CreateFormProps) {
  const ids = { name: useId(), description: useId(), clone: useId(), hint: useId() };
  const { starters, failed } = useStarters();
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState('');
  const [pick, setPick] = useState<GalleryChoice | null>(pickOf(initialFrom));
  const [templateId, setTemplateId] = useState(
    typeof initialFrom === 'object' && 'templateId' in initialFrom ? initialFrom.templateId : '',
  );
  const [error, setError] = useState<string | null>(null);

  const choose = (value: GalleryChoice) => {
    setPick(value);
    setTemplateId('');
    const starter = starters.find((item) => `${STARTER_PREFIX}${item.id}` === value);
    // 选起步模板时帮忙起个名字（只在名称仍空着时），与后端"（副本）"默认一致。
    if (starter && name.trim() === '') setName(`${starter.name}（副本）`.slice(0, LIMITS.NAME_MAX));
  };

  const chooseClone = (value: string) => {
    setTemplateId(value);
    setPick(value === '' ? 'blank' : null);
  };

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (loading) return;
    if (name.trim() === '') {
      setError(t.nameRequired);
      return;
    }
    setError(null);
    void onSubmit({ name: name.trim(), description: description.trim(), from: toFrom(pick, templateId) });
  };

  return (
    <form onSubmit={submit} noValidate className="space-y-3.5">
      <h2 className="text-[15px] font-semibold tracking-tight">{t.title}</h2>
      <div>
        <label htmlFor={ids.name} className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
          {t.name}
        </label>
        <Input
          id={ids.name}
          value={name}
          maxLength={LIMITS.NAME_MAX}
          onChange={(event) => setName(event.target.value)}
          placeholder={t.namePlaceholder}
          invalid={error !== null}
          aria-describedby={ids.hint}
          autoFocus
        />
        <p id={ids.hint} className="mt-1 text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">
          {error ? <span className="text-[var(--danger)]">{error} · </span> : null}
          {t.nameHint}
        </p>
      </div>
      <div>
        <label htmlFor={ids.description} className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
          {t.description}
        </label>
        <Textarea
          id={ids.description}
          rows={2}
          value={description}
          maxLength={LIMITS.DESCRIPTION_MAX}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>
      <fieldset className="min-w-0 space-y-2">
        <legend className="mb-1 text-[12px] font-medium text-[var(--text-secondary)]">{t.from}</legend>
        <StarterGallery starters={starters} value={pick} onChange={choose} disabled={loading} />
        <p className="text-[11.5px] leading-relaxed text-[var(--text-tertiary)]" role={failed ? 'status' : undefined}>
          {failed ? g.unavailable : g.hint}
        </p>
        {templates.length > 0 ? (
          <div>
            <label htmlFor={ids.clone} className="mb-1 block text-[12px] font-medium text-[var(--text-secondary)]">
              {g.cloneLabel}
            </label>
            <NativeSelect
              id={ids.clone}
              value={templateId}
              onChange={(event) => chooseClone(event.target.value)}
              className="w-full"
            >
              <option value="">{g.cloneNone}</option>
              {templates.map((template) => (
                <option key={template.id} value={template.id}>
                  {template.name}
                </option>
              ))}
            </NativeSelect>
          </div>
        ) : null}
      </fieldset>
      <div className="flex justify-end gap-2 pt-1">
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t.cancel}
        </Button>
        <Button type="submit" variant="primary" loading={loading}>
          {t.submit}
        </Button>
      </div>
    </form>
  );
}
