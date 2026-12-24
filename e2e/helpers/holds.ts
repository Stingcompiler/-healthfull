/**
 * An item of its own with two batches in the outpatient pharmacy, for the specs and screens of
 * batches on hold (ADR 0037): a hold on a seeded batch would stop the specs that dispense it.
 */
import { apiAs, seededCatalog } from "./api";

export interface HoldItem {
  itemId: number;
  code: string;
  nameEn: string;
  nameAr: string;
  storeId: number;
  /** The batch the pharmacist is offered first, and the one after it. */
  near: { id: number; no: string };
  far: { id: number; no: string };
}

function dayFromNow(days: number): string {
  return new Date(Date.now() + days * 24 * 3600 * 1000).toISOString().slice(0, 10);
}

/** Creates the drug, its price from now on, the item and a posted receipt of both batches. */
export async function holdItem(mark: string, storage: "fridge" | "frozen"): Promise<HoldItem> {
  const boss = await apiAs("admin");
  const pharmacist = await apiAs("pharmacist");
  const seeded = await seededCatalog();
  const cash = seeded.price_lists.CASH ?? 0;
  const storeId = seeded.stores.PHA ?? 0;
  const code = `E2E-HD-${mark}`;
  // Long on purpose: the longest names a pharmacy list carries.
  const nameEn = `Insulin glargine 100 units/ml prefilled injection pen ${mark}`;
  const nameAr = `إنسولين جلارجين طويل المفعول ١٠٠ وحدة لكل مل قلم حقن معبأ مسبقاً ${mark}`;
  const service = await boss.post<{ id: number }>("/api/catalog/services", {
    code,
    name_en: nameEn,
    name_ar: nameAr,
    kind: "drug",
  });
  const item = await boss.post<{ id: number }>("/api/pharmacy/items", {
    service_id: service.id,
    generic_name: nameEn,
    generic_name_ar: nameAr,
    storage,
    base_unit_code: "pen",
    base_unit_name_ar: "قلم",
    base_unit_name_en: "pen",
  });
  const list = `/api/catalog/price-lists/${String(cash)}`;
  const { current_version_id } = await boss.get<{ current_version_id: number }>(list);
  await boss.post(`${list}/reviewed-prices`, {
    items: [{ service_id: service.id, unit_price: "9000" }],
    seen_version_id: current_version_id,
    start_now: true,
    reason: "New item",
  });
  const [supplier] = await pharmacist.get<{ id: number }[]>("/api/pharmacy/suppliers");
  const line = (batch_no: string, days: number) => ({
    item_id: item.id,
    batch_no,
    expiry_date: dayFromNow(days),
    quantity: 30,
    unit_cost: "5200.50",
  });
  const receipt = await pharmacist.post<{ id: number }>("/api/pharmacy/receipts", {
    supplier_id: supplier?.id,
    store_id: storeId,
    supplier_invoice_no: `HD-${mark}`,
    lines: [line(`NEAR-${mark}`, 200), line(`FAR-${mark}`, 500)],
  });
  await pharmacist.post(`/api/pharmacy/receipts/${String(receipt.id)}/post`);
  const found = await pharmacist.get<{ batch_id: number; batch_no: string }[]>(`/api/pharmacy/batches?q=${mark}`);
  const batch = (no: string) => {
    const row = found.find((b) => b.batch_no === no);
    if (!row) throw new Error(`batch ${no} was not received`);
    return { id: row.batch_id, no };
  };
  return { itemId: item.id, code, nameEn, nameAr, storeId, near: batch(`NEAR-${mark}`), far: batch(`FAR-${mark}`) };
}
