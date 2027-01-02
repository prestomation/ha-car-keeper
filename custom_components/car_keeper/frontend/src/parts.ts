// The Parts list of a job form: the consumables of Home Keeper that a service of the job
// uses. Pure code: the tab gives the appliances from `home_keeper.list_assets`. The list is
// a part of the draft of the form (`drafts.ts`): `<form>-part-<key>` is the check mark, and
// `<form>-amount-<key>` is the amount.
import { shown, type Draft, type DraftValue } from './drafts';
import type { Rec } from './model';

export interface PartRow {
  /** The appliance and the part. It is the end of the `data-k` of each control. */
  key: string;
  asset_id: string;
  part_id: string;
  /** The name of the part, or "" for a part that Home Keeper does not have now. */
  name: string;
  /** The name of the appliance, when it is not the one of the car. */
  appliance: string;
  /** The stock, or null for a part that Home Keeper does not count. */
  stock: number | null;
  unit: string;
  /** The job has this part in the stored record. */
  isLinked: boolean;
  /**
   * The amount in the stored record, else what 1 completion uses in Home Keeper. A service
   * call can link a part 2 times, and Home Keeper takes the sum.
   */
  amount: number;
}

const keyOf = (link: Rec): string => `${link.asset_id}/${link.part_id}`;

function partRow(asset: Rec | undefined, part: Rec | undefined, ids: Rec, appliance: string, links: Rec[]): PartRow {
  const mine = links.filter((link) => keyOf(link) === keyOf(ids));
  return {
    key: keyOf(ids),
    asset_id: ids.asset_id,
    part_id: ids.part_id,
    name: asset && part ? String(part.name ?? '') : '',
    appliance,
    stock: typeof part?.stock === 'number' ? part.stock : null,
    unit: String(part?.stock_unit ?? ''),
    isLinked: mine.length > 0,
    amount: mine.length
      ? mine.reduce((sum, link) => sum + Number(link.quantity), 0)
      : Number(part?.consume_quantity ?? 1),
  };
}

/**
 * The rows of the list: the consumables of the appliance of the car, then each other part
 * that the job has. With no reply of Home Keeper there are no rows, so the list does not
 * show and a save sends no parts.
 */
export function partRows(assets: Rec[] | undefined, assetId: unknown, links: Rec[]): PartRow[] {
  if (!assets) return [];
  const own = assets.find((a) => a.id === assetId);
  const rows = ((own?.parts ?? []) as Rec[])
    .filter((part) => part.type === 'consumable')
    .map((part) => {
      const ids = { asset_id: own!.id, part_id: part.id };
      return partRow(own, part, ids, '', links);
    });
  const known = new Set(rows.map((row) => row.key));
  for (const link of links) {
    if (known.has(keyOf(link))) continue;
    known.add(keyOf(link));
    const asset = assets.find((a) => a.id === link.asset_id);
    const part = ((asset?.parts ?? []) as Rec[]).find((p) => p.id === link.part_id);
    rows.push(partRow(asset, part, link, asset && asset !== own ? String(asset.name ?? '') : '', links));
  }
  return rows;
}

/** Whether the check mark of *row* shows. */
export function partOn(form: string, draft: Draft | undefined, row: PartRow): boolean {
  return Boolean(shown(draft, `${form}-part-${row.key}`, row.isLinked));
}

/**
 * The `parts` of a save: undefined when the user changed nothing in the list, or
 * "bad_amount". A part that the user did not touch keeps its stored amount.
 */
export function partsData(
  form: string,
  rows: PartRow[],
  links: Rec[],
  values: Record<string, DraftValue>,
): Rec[] | undefined | 'bad_amount' {
  let out = links.map((link) => ({ ...link }));
  let isChanged = false;
  for (const row of rows) {
    const mark = values[`${form}-part-${row.key}`];
    const typed = values[`${form}-amount-${row.key}`];
    const isOn = mark === undefined ? row.isLinked : Boolean(mark);
    if (!isOn) {
      if (!row.isLinked) continue;
      out = out.filter((link) => keyOf(link) !== row.key);
      isChanged = true;
      continue;
    }
    const amount = typed === undefined ? row.amount : Number(String(typed).trim());
    if (!Number.isFinite(amount) || amount <= 0) {
      // A stored amount that the user did not touch is not an error of this form.
      if (typed === undefined && row.isLinked) continue;
      return 'bad_amount';
    }
    if (row.isLinked && amount === row.amount) continue;
    const at = out.findIndex((link) => keyOf(link) === row.key);
    const link = { asset_id: row.asset_id, part_id: row.part_id, quantity: amount };
    // The changed part keeps its place in the list.
    out = out.filter((other, i) => i === at || keyOf(other) !== row.key);
    if (at < 0) out.push(link);
    else out[at] = link;
    isChanged = true;
  }
  return isChanged ? out : undefined;
}
