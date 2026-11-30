import { NextResponse } from "next/server";
import { store } from "@/lib/store";
import type { Status } from "@/lib/types";

type Input = { title: string; description?: string; status?: string };

export async function POST(req: Request) {
  const body = await req.json();
  if (!Array.isArray(body.issues)) {
    return NextResponse.json({ error: "issues must be an array" }, { status: 400 });
  }
  const created = body.issues
    .filter((i: Input) => typeof i.title === "string" && i.title.length > 0)
    .map((i: Input) =>
      store.create({ title: i.title, description: i.description, status: i.status as Status }),
    );
  return NextResponse.json(created, { status: 201 });
}
