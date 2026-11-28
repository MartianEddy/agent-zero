import { relay } from "@/lib/auth-proxy";

export const POST = () => relay("/logout-others", { method: "POST" });
