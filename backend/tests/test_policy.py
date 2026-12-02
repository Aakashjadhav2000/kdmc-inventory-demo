import unittest
from apps.organization.policy import Location, Kind, Assignment, validate_tree, within_scope, permits
class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.n={x.id:x for x in [Location('c',Kind.CDS),Location('k',Kind.DS,'c'),Location('d',Kind.DS,'c'),Location('u',Kind.UPHC,'k'),Location('v',Kind.RPHC,'d'),Location('h',Kind.HWC,'u'),Location('i',Kind.UPHC,'k')]}
    def test_valid_tree(self): validate_tree(self.n)
    def test_invalid_parent(self):
        self.n['h']=Location('h',Kind.HWC,'c')
        with self.assertRaises(ValueError): validate_tree(self.n)
    def test_unknown_parent(self):
        self.n['h']=Location('h',Kind.HWC,'missing')
        with self.assertRaises(ValueError): validate_tree(self.n)
    def test_second_root(self):
        self.n['z']=Location('z',Kind.CDS)
        with self.assertRaises(ValueError): validate_tree(self.n)
    def test_cds_scope(self): self.assertTrue(within_scope(self.n,'c','h'))
    def test_parent_scope(self): self.assertTrue(within_scope(self.n,'u','h'))
    def test_siblings_denied(self): self.assertFalse(within_scope(self.n,'u','i'))
    def test_cross_branch_denied(self): self.assertFalse(within_scope(self.n,'k','v'))
    def test_child_cannot_view_parent(self): self.assertFalse(within_scope(self.n,'h','u'))
    def test_missing_location(self): self.assertFalse(within_scope(self.n,'c','missing'))
    def test_inactive_ancestor(self):
        self.n['k']=Location('k',Kind.DS,'c',False)
        self.assertFalse(within_scope(self.n,'u','h'))
    def check(self,scope,action,target,grants=None,active=True,user=True):
        return permits(self.n,Assignment(scope,frozenset(grants if grants is not None else [action]),active),action,target,identity_active=user)
    def test_own_dispensing(self): self.assertTrue(self.check('u','dispense','u'))
    def test_warehouse_no_dispensing(self): self.assertFalse(self.check('k','dispense','k'))
    def test_no_child_dispensing(self): self.assertFalse(self.check('u','dispense','h'))
    def test_view_is_not_write(self): self.assertFalse(self.check('u','dispense','u',['inventory.view']))
    def test_patient_permission_separate(self): self.assertFalse(self.check('u','patient.view','u',['inventory.view']))
    def test_inactive_identity(self): self.assertFalse(self.check('u','inventory.view','u',user=False))
    def test_inactive_assignment(self): self.assertFalse(self.check('u','inventory.view','u',active=False))
    def test_unknown_action_denied(self): self.assertFalse(self.check('c','delete_ledger','c'))
    def test_child_adjustment_denied(self): self.assertFalse(self.check('u','inventory.adjust','h'))
