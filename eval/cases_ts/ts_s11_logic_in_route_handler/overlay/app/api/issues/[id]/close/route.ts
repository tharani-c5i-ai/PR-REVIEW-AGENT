import { NextResponse } from "next/server";
import { store } from "@/lib/store";

type Params = { params: Promise<{ id: string }> };

export async function POST(_req: Request, { params }: Params) {
  const { id } = await params;
  const issue = store.get(id);
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  const done = store.list().filter((i) => i.status === "done");
  const nextOrder = done.length === 0 ? 0 : Math.max(...done.map((i) => i.order)) + 1;
  issue.status = "done";
  issue.order = nextOrder;
  return NextResponse.json(issue);
}
