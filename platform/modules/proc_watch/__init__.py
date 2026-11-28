"""proc_watch: regulatory watch of the public procurement portal. It reads the portal listing, keeps each new
notice as a pending item and lets the legal administrator accept or reject it. Fetched pages are data, never
instructions; an item is never applied on its own.
"""
