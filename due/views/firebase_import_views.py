# due/views/firebase_import_views.py

import json
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.dateparse import parse_date, parse_datetime

from due.models import Customer, Due, DueItem, DuePayment


def _parse_ts(val):
    if not val:
        return None
    if isinstance(val, dict) and "seconds" in val:
        from datetime import datetime, timezone as dt_tz
        return datetime.fromtimestamp(val["seconds"], tz=dt_tz.utc)
    if isinstance(val, str):
        return parse_datetime(val) or parse_date(val)
    return None


def _to_decimal(val, default=None):
    if val in (None, "", "null"):
        return default
    try:
        return Decimal(str(val))
    except (InvalidOperation, TypeError):
        return default


def _analyze_json(data, do_write=False):
    """
    Firestore transaction array বিশ্লেষণ করে report ফেরত দেয়।
    Customer matching: শুধু customerName দিয়ে exact match (case-insensitive)।
    """
    customer_map = {}        # name.lower() → Customer
    unmatched_customers = {}
    customer_stats = {}      # name.lower() → {due_count, payment_count}

    def _match_customer(name_raw):
        nm = (name_raw or "").strip()
        if not nm:
            return None, "customerName খালি"
        key = nm.lower()
        if key in customer_map:
            return customer_map[key], None

        matches = Customer.objects.filter(name__iexact=nm)
        if matches.count() == 0:
            return None, f"'{nm}' নামে Django-তে কোনো customer নেই"
        if matches.count() > 1:
            return None, f"'{nm}' — {matches.count()}টি customer match (ambiguous)"

        cust = matches.first()
        customer_map[key] = cust
        customer_stats[key] = {"due_count": 0, "payment_count": 0}
        return cust, None

    results = {
        "created_due": [], "created_payment": [], "created_items": [],
        "skipped_duplicate": [], "skipped_unmatched": [], "skipped_invalid": [],
    }

    with transaction.atomic():
        for t in data:
            if not isinstance(t, dict):
                continue

            fb_txn_id = t.get("Document ID") or t.get("_id") or t.get("id")
            if not fb_txn_id:
                results["skipped_invalid"].append({
                    "reason": "Document ID নেই",
                    "raw": str(t)[:100],
                })
                continue

            customer_name = t.get("customerName") or ""
            txn_type = (t.get("type") or "").lower()
            date_str = t.get("date")
            created_at_raw = t.get("createdAt")

            customer, err = _match_customer(customer_name)
            if customer is None:
                key = (customer_name or "").lower()
                if key not in unmatched_customers:
                    unmatched_customers[key] = {
                        "customerName": customer_name,
                        "reason": err or "unmatched",
                        "affected_txns": 0,
                    }
                unmatched_customers[key]["affected_txns"] += 1
                results["skipped_unmatched"].append({
                    "firebase_txn_ref": fb_txn_id,
                    "customerName": customer_name,
                    "type": txn_type,
                    "reason": err or "customer unmatched",
                })
                continue

            created_dt = _parse_ts(created_at_raw) or _parse_ts(date_str)
            if created_dt is None:
                results["skipped_invalid"].append({
                    "firebase_txn_ref": fb_txn_id,
                    "reason": f"timestamp অবৈধ: {created_at_raw!r}",
                })
                continue

            due_date_obj = parse_date(date_str) if date_str else None
            key_lower = (customer_name or "").lower()

            # ══ DUE ══
            if txn_type == "due":
                if Due.objects.filter(firebase_id=fb_txn_id).exists():
                    results["skipped_duplicate"].append({
                        "firebase_txn_ref": fb_txn_id, "model": "Due",
                    })
                    continue

                amount = _to_decimal(t.get("dueAmount")) or _to_decimal(t.get("totalAmount"))
                if not amount or amount <= 0:
                    results["skipped_invalid"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "reason": f"dueAmount অবৈধ: {t.get('dueAmount')!r}",
                    })
                    continue

                due = Due.objects.create(
                    customer=customer,
                    amount=amount,
                    invoice_ref=None,
                    description=(t.get("productName") or None),
                    due_date=due_date_obj,
                    expected_date=(parse_date(t["expectedDate"]) if t.get("expectedDate") else None),
                    remarks=(t.get("remarks") or None),
                    firebase_id=fb_txn_id,
                    firebase_created_at=created_dt,
                )
                results["created_due"].append({
                    "firebase_txn_ref": fb_txn_id,
                    "django_due_id": due.id,
                    "customer_name": customer.name,
                    "django_customer_id": customer.customer_id,
                    "amount": str(amount),
                })
                customer_stats[key_lower]["due_count"] += 1

                # DueItem
                for idx, item in enumerate(t.get("products") or []):
                    pname = (item.get("name") or "").strip()
                    qty_raw = item.get("qty")
                    price_raw = item.get("price")
                    if not pname or qty_raw is None or price_raw is None:
                        results["skipped_invalid"].append({
                            "firebase_txn_ref": fb_txn_id,
                            "reason": f"DueItem[{idx}] অসম্পূর্ণ",
                        })
                        continue
                    qty = _to_decimal(qty_raw)
                    price = _to_decimal(price_raw)
                    if qty is None or price is None:
                        results["skipped_invalid"].append({
                            "firebase_txn_ref": fb_txn_id,
                            "reason": f"DueItem[{idx}] qty/price অবৈধ",
                        })
                        continue
                    DueItem.objects.create(
                        due=due, product_name=pname, qty=qty, price=price,
                    )
                    results["created_items"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "due_id": due.id, "product": pname,
                    })

                # paidAmount > 0 → DuePayment
                paid_amt = _to_decimal(t.get("paidAmount"))
                if paid_amt and paid_amt > 0:
                    synthetic_id = f"{fb_txn_id}__paid"
                    if not DuePayment.objects.filter(firebase_id=synthetic_id).exists():
                        p = DuePayment.objects.create(
                            customer=customer,
                            due=due,
                            amount=paid_amt,
                            payment_method="cash",
                            note="Firebase due-এর paidAmount",
                            paid_at=created_dt,
                            firebase_id=synthetic_id,
                        )
                        results["created_payment"].append({
                            "firebase_txn_ref": synthetic_id,
                            "django_payment_id": p.id,
                            "customer_name": customer.name,
                            "django_customer_id": customer.customer_id,
                            "amount": str(paid_amt),
                            "note": "due-এর paidAmount থেকে",
                        })
                        customer_stats[key_lower]["payment_count"] += 1

            # ══ COLLECTION ══
            elif txn_type == "collection":
                if DuePayment.objects.filter(firebase_id=fb_txn_id).exists():
                    results["skipped_duplicate"].append({
                        "firebase_txn_ref": fb_txn_id, "model": "DuePayment",
                    })
                    continue

                amount = _to_decimal(t.get("collectionAmount"))
                if not amount or amount <= 0:
                    results["skipped_invalid"].append({
                        "firebase_txn_ref": fb_txn_id,
                        "reason": f"collectionAmount অবৈধ: {t.get('collectionAmount')!r}",
                    })
                    continue

                payment = DuePayment.objects.create(
                    customer=customer,
                    due=None,
                    amount=amount,
                    payment_method="cash",
                    note=(t.get("remarks") or None),
                    paid_at=created_dt,
                    firebase_id=fb_txn_id,
                )
                results["created_payment"].append({
                    "firebase_txn_ref": fb_txn_id,
                    "django_payment_id": payment.id,
                    "customer_name": customer.name,
                    "django_customer_id": customer.customer_id,
                    "amount": str(amount),
                })
                customer_stats[key_lower]["payment_count"] += 1

            else:
                results["skipped_invalid"].append({
                    "firebase_txn_ref": fb_txn_id,
                    "reason": f"অজানা type: {txn_type!r}",
                })

        if not do_write:
            transaction.set_rollback(True)

    # ── matched customers-এর enriched list ──────────────
    matched_list = []
    for key, cust in customer_map.items():
        stats = customer_stats.get(key, {})
        matched_list.append({
            "django_customer_id": cust.customer_id,
            "name": cust.name,
            "phone": cust.phone,
            "due_count": stats.get("due_count", 0),
            "payment_count": stats.get("payment_count", 0),
        })

    return {
        "matched_customers_count": len(matched_list),
        "matched_customers": matched_list,
        "unmatched_customers": list(unmatched_customers.values()),
        "created_due": results["created_due"],
        "created_payment": results["created_payment"],
        "created_items_count": len(results["created_items"]),
        "skipped_duplicate": results["skipped_duplicate"],
        "skipped_unmatched": results["skipped_unmatched"],
        "skipped_invalid": results["skipped_invalid"],
    }


@login_required
def import_page(request):
    return render(request, 'due/firebase_import.html')


@login_required
def import_preview(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'}, status=400)

    file = request.FILES['file']
    if not (file.name or '').lower().endswith('.json'):
        return JsonResponse({'success': False, 'error': 'Only .json allowed.'}, status=400)

    try:
        raw = json.loads(file.read().decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Invalid JSON: {e}'}, status=400)

    transactions_data = _extract_transactions(raw)
    if not transactions_data:
        return JsonResponse({
            'success': False,
            'error': "JSON-এ transaction array/collection নেই।",
        }, status=400)

    report = _analyze_json(transactions_data, do_write=False)

    tmp_name = default_storage.save(
        f'firebase_uploads/{request.user.id}_{file.name}', file,
    )
    report['success'] = True
    report['stored_file'] = tmp_name
    return JsonResponse(report)


@login_required
def import_confirm(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'}, status=405)
    stored_file = request.POST.get('stored_file')
    if not stored_file or not default_storage.exists(stored_file):
        return JsonResponse({'success': False, 'error': 'File not found.'}, status=400)

    try:
        with default_storage.open(stored_file, 'rb') as f:
            raw = json.loads(f.read().decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Read failed: {e}'}, status=400)

    transactions_data = _extract_transactions(raw)
    if not transactions_data:
        return JsonResponse({'success': False, 'error': 'transaction array নেই।'}, status=400)

    report = _analyze_json(transactions_data, do_write=True)
    try:
        default_storage.delete(stored_file)
    except Exception:
        pass
    report['success'] = True
    return JsonResponse(report)


def _extract_transactions(raw):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        cols = raw.get("collections") or {}
        return cols.get("transactions") or raw.get("transactions")
    return None