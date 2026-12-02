import os
import tempfile
from decimal import Decimal

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import override_settings

from audit.models import AuditLog
from categories.models import Category
from products.models import Product, Variant, ProductImage, StockMovement, Brand
from .base import StoreTestCase, png


class StaffPermissionTests(StoreTestCase):
    def setUp(self): self.setup_store()

    def test_staff_without_groups_has_no_access(self):
        bare = self.make_staff('bare@example.com', groups=[])
        c = self.api(bare)
        for url in ('/api/v1/staff/products/', '/api/v1/staff/orders/', '/api/v1/staff/variants/', '/api/v1/staff/stock-movements/'):
            self.assertEqual(c.get(url).status_code, 403, url)

    def test_customer_has_no_staff_access(self):
        self.assertEqual(self.api(self.customer).get('/api/v1/staff/products/').status_code, 403)

    def test_groups_grant_only_their_area(self):
        order_mgr = self.api(self.make_staff('o@example.com', ['Order Manager']))
        self.assertEqual(order_mgr.get('/api/v1/staff/orders/').status_code, 200)
        self.assertEqual(order_mgr.get('/api/v1/staff/products/').status_code, 403)
        self.assertEqual(order_mgr.post('/api/v1/staff/products/', {'name': 'x', 'slug': 'x', 'category': self.category.pk}, format='json').status_code, 403)
        catalog = self.api(self.make_staff('c@example.com', ['Catalog Manager']))
        self.assertEqual(catalog.get('/api/v1/staff/products/').status_code, 200)
        self.assertEqual(catalog.get('/api/v1/staff/orders/').status_code, 403)
        inv = self.api(self.make_staff('i@example.com', ['Inventory Manager']))
        self.assertEqual(inv.get('/api/v1/staff/stock-movements/').status_code, 200)
        self.assertEqual(inv.post('/api/v1/staff/products/', {'name': 'x', 'slug': 'x', 'category': self.category.pk}, format='json').status_code, 403)

    def test_staff_writes_are_audited(self):
        c = self.api(self.staff)
        r = c.post('/api/v1/staff/brands/', {'name': 'Acme', 'slug': 'acme'}, format='json'); self.assertEqual(r.status_code, 201)
        c.patch(f"/api/v1/staff/brands/{r.data['id']}/", {'name': 'Acme 2'}, format='json')
        c.delete(f"/api/v1/staff/brands/{r.data['id']}/")
        actions = list(AuditLog.objects.filter(target_type='products.brand').values_list('action', flat=True))
        self.assertEqual(sorted(actions), ['products.brand.create', 'products.brand.deactivate', 'products.brand.update'])
        log = AuditLog.objects.filter(action='products.brand.create').get()
        self.assertEqual(log.actor, self.staff); self.assertEqual(log.actor_email, self.staff.email)

    def test_default_groups_exist(self):
        self.assertEqual(set(Group.objects.values_list('name', flat=True)), {'Catalog Manager', 'Inventory Manager', 'Order Manager', 'Payment Manager'})


class CatalogRuleTests(StoreTestCase):
    def setUp(self): self.setup_store(); self.c = self.api(self.staff)

    def test_category_cycles_rejected(self):
        a = self.c.post('/api/v1/staff/categories/', {'name': 'A', 'slug': 'a'}, format='json').data['id']
        b = self.c.post('/api/v1/staff/categories/', {'name': 'B', 'slug': 'b', 'parent': a}, format='json').data['id']
        self.assertEqual(self.c.patch(f'/api/v1/staff/categories/{a}/', {'parent': b}, format='json').status_code, 400)
        self.assertEqual(self.c.patch(f'/api/v1/staff/categories/{a}/', {'parent': a}, format='json').status_code, 400)

    def test_inactive_category_brand_and_product_hidden(self):
        child = Category.objects.create(name='Tees', slug='tees', parent=self.category)
        p2 = Product.objects.create(name='Tee 2', slug='tee-2', category=child, is_active=True)
        Variant.objects.create(product=p2, sku='T2', price=Decimal('10'), stock=1)
        slugs = lambda: {p['slug'] for p in self.api().get('/api/v1/products/').data['results']}
        self.assertEqual(slugs(), {'t-shirt', 'tee-2'})
        self.category.is_active = False; self.category.save()      # hides the whole subtree
        self.assertEqual(slugs(), set())
        self.assertEqual(self.api().get('/api/v1/categories/tees/').status_code, 404)
        self.category.is_active = True; self.category.save()
        brand = Brand.objects.create(name='B', slug='b'); Product.objects.filter(pk=self.product.pk).update(brand=brand)
        brand.is_active = False; brand.save(); self.assertEqual(slugs(), {'tee-2'})
        self.variant.is_active = False; self.variant.save(); Product.objects.filter(pk=self.product.pk).update(brand=None)
        self.assertEqual(slugs(), {'tee-2'})  # product without an active variant is not listed

    def test_pagination_is_stable_with_equal_prices(self):
        for i in range(25):
            p = Product.objects.create(name=f'P{i}', slug=f'p{i}', category=self.category, is_active=True)
            Variant.objects.create(product=p, sku=f'S{i}', price=Decimal('50.00'), stock=1)
        seen = []
        for page in (1, 2):
            seen += [p['id'] for p in self.api().get(f'/api/v1/products/?ordering=min_price&page={page}').data['results']]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(seen), 26)

    def test_json_limits(self):
        base = {'name': 'N', 'slug': 'n', 'category': self.category.pk}
        post = lambda **kw: self.c.post('/api/v1/staff/products/', {**base, **kw}, format='json')
        self.assertEqual(post(specifications={f'k{i}': 'v' for i in range(51)}).status_code, 400)
        self.assertEqual(post(specifications={'a': 'x' * 9000}).status_code, 400)
        self.assertEqual(post(specifications={'a': {'b': {'c': {'d': {'e': 1}}}}}).status_code, 400)
        self.assertEqual(post(specifications='not-an-object').status_code, 400)
        self.assertEqual(post(specifications={'material': 'cotton', 'care': {'wash': '30C'}}).status_code, 201)
        v = lambda **kw: self.c.post('/api/v1/staff/variants/', {'product': self.product.pk, 'price': '10.00', **kw}, format='json')
        self.assertEqual(v(sku='A1', attributes={'color': {'nested': 1}}).status_code, 400)
        self.assertEqual(v(sku='A2', attributes={f'k{i}': 'v' for i in range(11)}).status_code, 400)
        self.assertEqual(v(sku='A3', attributes={'color': 'x' * 101}).status_code, 400)
        self.assertEqual(v(sku='A4', attributes={'color': 'Black', 'size': 'M'}).status_code, 201)

    def test_db_constraints(self):
        for kw in ({'price': Decimal('0')}, {'price': Decimal('10'), 'sale_price': Decimal('11')}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Variant.objects.create(product=self.product, sku='BAD', **kw)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Variant.objects.create(product=self.product, sku='TEE-M', price=Decimal('1'))   # duplicate SKU
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockMovement.objects.create(variant=self.variant, change=0, stock_after=1, reason='adjustment')


class ImageTests(StoreTestCase):
    def setUp(self):
        self.setup_store(); self.c = self.api(self.staff)
        self.media = tempfile.TemporaryDirectory(); self.addCleanup(self.media.cleanup)
        override = override_settings(MEDIA_ROOT=self.media.name); override.enable(); self.addCleanup(override.disable)

    def upload(self, f=None):
        return self.c.post('/api/v1/staff/images/', {'product': self.product.pk, 'image': f or png()}, format='multipart')

    def test_valid_upload_and_rejections(self):
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.upload(png('bad.txt')).status_code, 400)                      # extension/content mismatch
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.assertEqual(self.upload(SimpleUploadedFile('fake.png', b'not an image', 'image/png')).status_code, 400)
        self.assertEqual(self.upload(png(size=(50, 50))).status_code, 400)                  # too small
        with override_settings(MAX_IMAGE_DIMENSION=150): self.assertEqual(self.upload().status_code, 400)
        with override_settings(MAX_IMAGE_BYTES=100): self.assertEqual(self.upload().status_code, 400)

    @override_settings(MAX_IMAGES_PER_PRODUCT=2)
    def test_image_count_limit(self):
        self.assertEqual(self.upload().status_code, 201); self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.upload().status_code, 400)

    def test_file_removed_only_after_commit_and_only_if_unreferenced(self):
        with self.captureOnCommitCallbacks(execute=True):
            img_id = self.upload().data['id']
        img = ProductImage.objects.get(pk=img_id); path = img.image.path
        self.assertTrue(os.path.exists(path))
        twin = ProductImage.objects.create(product=self.product, image=img.image.name)      # second row, same file
        with self.captureOnCommitCallbacks(execute=True):
            self.c.delete(f'/api/v1/staff/images/{img_id}/')
        self.assertTrue(os.path.exists(path))                                                # still referenced
        with self.captureOnCommitCallbacks(execute=True):
            twin.delete()
        self.assertFalse(os.path.exists(path))

    def test_rollback_keeps_file(self):
        img = ProductImage.objects.create(product=self.product, image=self.upload().data['image'].split('/media/')[-1])
        path = img.image.path
        try:
            with transaction.atomic():
                img.delete(); raise RuntimeError
        except RuntimeError: pass
        self.assertTrue(os.path.exists(path))

    def test_cleanup_command_dry_run_and_apply(self):
        from django.core.management import call_command
        from io import StringIO
        orphan = os.path.join(self.media.name, 'products', '2020', '01', 'old.png')
        os.makedirs(os.path.dirname(orphan)); open(orphan, 'wb').write(b'x'); os.utime(orphan, (1, 1))
        fresh = os.path.join(self.media.name, 'products', 'fresh.png'); open(fresh, 'wb').write(b'x')
        out = StringIO(); call_command('cleanup_orphan_media', stdout=out)
        self.assertTrue(os.path.exists(orphan)); self.assertIn('dry run', out.getvalue())
        call_command('cleanup_orphan_media', '--apply', stdout=StringIO())
        self.assertFalse(os.path.exists(orphan)); self.assertTrue(os.path.exists(fresh))     # new uploads are never touched


class InventoryTests(StoreTestCase):
    def setUp(self): self.setup_store(stock=4); self.c = self.api(self.staff)

    def test_low_stock_filters_and_report(self):
        other = Variant.objects.create(product=self.product, sku='BIG', price=Decimal('5'), stock=500)
        gone = Variant.objects.create(product=self.product, sku='ZERO', price=Decimal('5'), stock=0)
        off = Variant.objects.create(product=self.product, sku='OFF', price=Decimal('5'), stock=1, is_active=False)
        ids = lambda r: {v['id'] for v in r.data['results']}
        self.assertEqual(ids(self.c.get('/api/v1/staff/variants/?low_stock=true')), {self.variant.pk, gone.pk})
        self.assertEqual(ids(self.c.get('/api/v1/staff/variants/?out_of_stock=true')), {gone.pk})
        self.assertNotIn(other.pk, ids(self.c.get('/api/v1/staff/variants/low-stock/')))
        report = self.c.get('/api/v1/staff/variants/low-stock/').data['results']
        self.assertEqual([v['sku'] for v in report], ['ZERO', 'TEE-M']); self.assertNotIn(off.pk, [v['id'] for v in report])

    def test_adjust_stock_ledger(self):
        r = self.c.post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': 6, 'note': 'restock'}, format='json')
        self.assertEqual(r.status_code, 200); self.assertEqual(r.data['stock'], 10)
        m = StockMovement.objects.get(); self.assertEqual((m.change, m.stock_after, m.reason, m.actor), (6, 10, 'adjustment', self.staff))
        self.assertEqual(self.c.post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': -11, 'note': 'x'}, format='json').status_code, 409)
        self.assertEqual(self.c.post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': 0, 'note': 'x'}, format='json').status_code, 400)
        self.assertEqual(self.c.post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': 1}, format='json').status_code, 400)
        self.variant.refresh_from_db(); self.assertEqual(self.variant.stock, 10)
        self.assertTrue(AuditLog.objects.filter(action='products.variant.adjust_stock').exists())

    def test_stock_edit_via_patch_is_ledgered_and_permissioned(self):
        self.c.patch(f'/api/v1/staff/variants/{self.variant.pk}/', {'stock': 9}, format='json')
        self.assertEqual(StockMovement.objects.get().change, 5)
        self.c.patch(f'/api/v1/staff/variants/{self.variant.pk}/', {'price': '1200.00'}, format='json')
        self.assertEqual(StockMovement.objects.count(), 1)                                  # price edit logs nothing
        no_stock = self.make_staff('c2@example.com', ['Catalog Manager'])
        no_stock.groups.set([]); from django.contrib.auth.models import Permission
        no_stock.user_permissions.set(Permission.objects.filter(codename__in=['view_variant', 'change_variant']))
        r = self.api(no_stock).patch(f'/api/v1/staff/variants/{self.variant.pk}/', {'stock': 99}, format='json')
        self.assertEqual(r.status_code, 403)
        inv = self.api(self.make_staff('inv@example.com', ['Inventory Manager']))
        self.assertEqual(inv.post(f'/api/v1/staff/variants/{self.variant.pk}/adjust-stock/', {'delta': 1, 'note': 'ok'}, format='json').status_code, 200)

    def test_new_variant_with_stock_creates_initial_movement(self):
        r = self.c.post('/api/v1/staff/variants/', {'product': self.product.pk, 'sku': 'NEW', 'price': '9.00', 'stock': 7}, format='json')
        self.assertEqual(r.status_code, 201); m = StockMovement.objects.get(variant_id=r.data['id']); self.assertEqual((m.change, m.stock_after), (7, 7))
