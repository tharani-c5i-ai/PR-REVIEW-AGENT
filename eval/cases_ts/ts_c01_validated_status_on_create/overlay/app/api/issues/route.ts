import { NextResponse } from "next/server";
import { store } from "@/lib/store";
import { isStatus } from "@/lib/types";

export async function GET() {
  return NextResponse.json(store.list());
}

export async function POST(req: Request) {
  const body = await req.json();
  if (!body.title || typeof body.title !== "string") {
    return NextResponse.json({ error: "title is required" }, { status: 400 });
  }
  if (body.status !== undefined && !isStatus(body.status)) {
    return NextResponse.json({ error: "invalid status" }, { status: 400 });
  }
  const issue = store.create(body);
  return NextResponse.json(issue, { status: 201 });
}
