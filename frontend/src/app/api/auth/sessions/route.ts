import { relay } from "@/lib/auth-proxy";

export const GET = () => relay("/sessions");
