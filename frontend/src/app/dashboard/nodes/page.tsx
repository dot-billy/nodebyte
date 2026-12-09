import { redirect } from "next/navigation";

export default async function NodesPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = new URLSearchParams({ layout: "table" });
  for (const [key, values] of Object.entries(await searchParams)) {
    if (key === "layout") continue;
    if (Array.isArray(values)) {
      for (const value of values) params.append(key, value);
    } else if (values !== undefined) {
      params.set(key, values);
    }
  }
  redirect(`/dashboard/inventory?${params}`);
}
