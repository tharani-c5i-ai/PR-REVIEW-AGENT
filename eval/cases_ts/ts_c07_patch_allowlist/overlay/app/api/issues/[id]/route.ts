import { NextResponse } from "next/server";
import { store } from "@/lib/store";
import { STATUSES } from "@/lib/types";

type Params = { params: Promise<{ id: string }> };

export async function GET(_req: Request, { params }: Params) {
  const { id } = await params;
  const issue = store.get(id);
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  return NextResponse.json(issue);
}

export async function PATCH(req: Request, { params }: Params) {
  const { id } = await params;
  const body = await req.json();
  const { title, description, status, order } = body;
  if (status !== undefined && !STATUSES.some((s) => s.key === status)) {
    return NextResponse.json({ error: "invalid status" }, { status: 400 });
  }
  const issue = store.update(id, { title, description, status, order });
  if (!issue) return NextResponse.json({ error: "Not found" }, { status: 404 });
  return NextResponse.json(issue);
}

export async function DELETE(_req: Request, { params }: Params) {
  const { id } = await params;
  const ok = store.delete(id);
  if (!ok) return NextResponse.json({ error: "Not found" }, { status: 404 });
  return new NextResponse(null, { status: 204 });
}
