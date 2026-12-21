# due/management/commands/import_firebase_backup.py

import json
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.dateparse import parse_date, parse_datetime

from due.models import Customer, Due, DueItem, DuePayment


class Command(BaseCommand):
    help = (
        "Firebase JSON backup import — শুধু name+phone match করা Django customer-এর "
        "অধীনে Due/Payment তৈরি করে। Firebase customer ID কোথাও সংরক্ষিত হয় না।"
    )

    def add_arguments(self, parser):
        parser.add_argument("json_path", type=str)
        parser.add_argument(
            "--confirm", action="store_true",
            help="Actually write to DB. Without this, dry-run only.",
        )

    def handle(self, *args, **options):
        json_path = options["json_path"]
        confirm = options["confirm"]

        # ── 1. Load JSON ──────────────────────────────────────
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise CommandError(f"File not found: {json_path}")
        except json.JSONDecodeError as e:
            raise CommandError(f"Invalid JSON: {e}")

        customers_raw = data.get("customers") or {}
        transactions_raw = data.get("transactions") or {}

        if not customers_raw:
            raise CommandError(
                "JSON-এ 'customers' section নেই — export format যাচাই করুন।"
            )

        # ── 2. name + phone দিয়ে Django Customer ম্যাচ ────────
        #    এই map শুধু runtime-এ ব্যবহার হবে।
        #    Firebase customer ID কোথাও DB-তে সংরক্ষিত হবে না।
        customer_map = {}          # fb_cid -> Django Customer instance
        unmatched_customers = []

        for fb_cid, cdata in customers_raw.items():
            name = (cdata.get("name") or "").strip()
            phone = (cdata.get("phone") or "").strip()

            if not name or not phone:
                unmatched_customers.append({
                    "firebase_customer_ref": fb_cid,
                    "name": name, "phone": phone,
                    "reason": "name অথবা phone খালি",
                })
                continue

            # requirement: name এবং phone দুটোই match করতে হবে
            matches = Customer.objects.filter(name=name, phone=phone)

            if matches.count() == 0:
                unmatched_customers.append({
                    "firebase_customer_ref": fb_cid,
                    "name": name, "phone": phone,
                    "reason": "Django-তে এই name+phone combo নেই",
                })
            elif matches.count() > 1:
                unmatched_customers.append({
                    "firebase_customer_ref": fb_cid,
                    "name": name, "phone": phone,
                    "reason": f"{matches.count()}টি customer match — ambiguous",
                })
            else:
                customer_map[fb_cid] = matches.first()

        # ── 3. Transactions প্রসেস ────────────────────────────
        results = {
            "created_due": [], "created_payment": [], "created_items": [],
            "skipped_duplicate": [], "skipped_unmatched": [], "skipped_invalid": [],
        }

        with transaction.atomic():
            for fb_txn_id, tdata in transactions_raw.items():
                fb_cid = tdata.get("customerId")
                txn_type = (tdata.get("type") or "").lower()
                amount_raw = tdata.get("amount")
                date_str = tdata.get("date")

                # ── Django Customer খুঁজে বের করা (name+phone match) ──
                customer = customer_map.get(fb_cid)
                if customer is None:
                    results["skipped_unmatched"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "type": txn_type, "amount": amount_raw,
                        "reason": "customer unmatched (name+phone মেলেনি)",
                    })
                    continue

                # ── amount যাচাই ──────────────────────────────
                try:
                    amount = Decimal(str(amount_raw))
                    if amount <= 0:
                        raise InvalidOperation
                except (InvalidOperation, TypeError):
                    results["skipped_invalid"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "reason": f"amount অবৈধ: {amount_raw!r}",
                    })
                    continue

                # ── timestamp parse ───────────────────────────
                created_dt = parse_datetime(date_str) if date_str else None
                if created_dt is None:
                    results["skipped_invalid"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "reason": f"date অবৈধ/অনুপস্থিত: {date_str!r}",
                    })
                    continue

                # ══ DUE ═══════════════════════════════════════
                if txn_type == "due":
                    if Due.objects.filter(firebase_id=fb_txn_id).exists():
                        results["skipped_duplicate"].append({
                            "firebase_txn_ref": fb_txn_id, "model": "Due",
                        })
                        continue

                    due = Due.objects.create(
                        customer=customer,            # ← Django Customer (FK)
                        amount=amount,
                        invoice_ref=tdata.get("invoice_ref") or None,
                        description=tdata.get("description") or None,
                        due_date=(parse_date(tdata["due_date"])
                                  if tdata.get("due_date") else None),
                        expected_date=(parse_date(tdata["expected_date"])
                                       if tdata.get("expected_date") else None),
                        remarks=tdata.get("remarks") or None,
                        firebase_id=fb_txn_id,        # ← শুধু transaction ID
                        firebase_created_at=created_dt,
                    )
                    results["created_due"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "django_due_id": due.id,
                        "django_customer_id": customer.customer_id,
                        "customer_name": customer.name,
                        "amount": str(amount),
                    })

                    # ── DueItem ───────────────────────────────
                    for idx, item in enumerate(tdata.get("items") or []):
                        pname = (item.get("product_name") or "").strip()
                        qty_raw = item.get("qty")
                        price_raw = item.get("price")

                        if not pname or qty_raw is None or price_raw is None:
                            results["skipped_invalid"].append({
                                "firebase_txn_ref": fb_txn_id,
                                "reason": f"DueItem[{idx}] অসম্পূর্ণ: {item}",
                            })
                            continue
                        try:
                            qty = Decimal(str(qty_raw))
                            price = Decimal(str(price_raw))
                        except InvalidOperation:
                            results["skipped_invalid"].append({
                                "firebase_txn_ref": fb_txn_id,
                                "reason": f"DueItem[{idx}] qty/price অবৈধ: {item}",
                            })
                            continue

                        DueItem.objects.create(
                            due=due, product_name=pname, qty=qty, price=price,
                        )
                        results["created_items"].append({
                            "firebase_txn_ref": fb_txn_id,
                            "due_id": due.id, "product": pname,
                        })

                # ══ PAYMENT ═══════════════════════════════════
                elif txn_type == "payment":
                    if DuePayment.objects.filter(firebase_id=fb_txn_id).exists():
                        results["skipped_duplicate"].append({
                            "firebase_txn_ref": fb_txn_id, "model": "DuePayment",
                        })
                        continue

                    method = (tdata.get("payment_method") or "cash").lower()
                    if method not in dict(DuePayment.PAYMENT_METHODS):
                        results["skipped_invalid"].append({
                            "firebase_txn_ref": fb_txn_id,
                            "reason": f"payment_method অবৈধ: {method!r}",
                        })
                        continue

                    payment = DuePayment.objects.create(
                        customer=customer,            # ← Django Customer (FK)
                        due=None,                     # JSON-এ নির্দিষ্ট Due link না থাকলে
                        amount=amount,
                        payment_method=method,
                        note=tdata.get("note") or None,
                        paid_at=created_dt,           # ← timestamp preserve
                        firebase_id=fb_txn_id,        # ← শুধু transaction ID
                    )
                    results["created_payment"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "django_payment_id": payment.id,
                        "django_customer_id": customer.customer_id,
                        "customer_name": customer.name,
                        "amount": str(amount),
                    })

                else:
                    results["skipped_invalid"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "reason": f"অজানা type: {txn_type!r}",
                    })

            # ── Dry-run হলে সব rollback ───────────────────────
            if not confirm:
                transaction.set_rollback(True)

        self._print_report(confirm, customer_map, unmatched_customers, results)

        if not confirm:
            self.stdout.write(self.style.WARNING(
                "\n[DRY RUN] কোনো ডেটা সংরক্ষিত হয়নি। "
                "প্রকৃত import করতে --confirm দিন।"
            ))

    # ──────────────────────────────────────────────────────────
    def _print_report(self, confirm, customer_map, unmatched_customers, results):
        mode = "CONFIRMED IMPORT" if confirm else "DRY RUN PREVIEW"
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n===== {mode} ====="))

        self.stdout.write(f"\nMatched Django customers: {len(customer_map)}")
        for fb_cid, c in customer_map.items():
            self.stdout.write(
                f"  Firebase ref '{fb_cid}' -> Django {c.customer_id} | "
                f"{c.name} | {c.phone}"
            )

        if unmatched_customers:
            self.stdout.write(self.style.WARNING(
                f"\nUnmatched customers ({len(unmatched_customers)}):"
            ))
            for u in unmatched_customers:
                self.stdout.write(f"  {u}")

        self.stdout.write(self.style.SUCCESS(
            f"\nDue তৈরি: {len(results['created_due'])}"
        ))
        for r in results["created_due"]:
            self.stdout.write(f"  {r}")

        self.stdout.write(self.style.SUCCESS(
            f"Payment তৈরি: {len(results['created_payment'])}"
        ))
        for r in results["created_payment"]:
            self.stdout.write(f"  {r}")

        self.stdout.write(f"DueItem তৈরি: {len(results['created_items'])}")

        if results["skipped_duplicate"]:
            self.stdout.write(self.style.WARNING(
                f"\nDuplicate skip ({len(results['skipped_duplicate'])}):"
            ))
            for r in results["skipped_duplicate"]:
                self.stdout.write(f"  {r}")

        if results["skipped_unmatched"]:
            self.stdout.write(self.style.ERROR(
                f"\nUnmatched customer-এর কারণে skip "
                f"({len(results['skipped_unmatched'])}):"
            ))
            for r in results["skipped_unmatched"]:
                self.stdout.write(f"  {r}")

        if results["skipped_invalid"]:
            self.stdout.write(self.style.ERROR(
                f"\nঅবৈধ ডেটা ({len(results['skipped_invalid'])}):"
            ))
            for r in results["skipped_invalid"]:
                self.stdout.write(f"  {r}")