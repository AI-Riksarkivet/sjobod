package v1alpha1

import (
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
)

// CatalogProjectReference names a project by its id in the catalog. The LakehouseProject that declares it may stand in
// another namespace, or may not exist.
type CatalogProjectReference struct {
	// ID is the project's id in the catalog.
	// +kubebuilder:validation:MinLength=3
	// +kubebuilder:validation:MaxLength=63
	// +kubebuilder:validation:Pattern=`^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`
	ID string `json:"id"`
}

// LockedPlace is a namespace a lock lies on, with everything beneath it.
type LockedPlace struct {
	// Warehouse is the id of a warehouse of the project.
	// +kubebuilder:validation:MinLength=3
	// +kubebuilder:validation:MaxLength=63
	// +kubebuilder:validation:Pattern=`^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`
	Warehouse string `json:"warehouse"`

	// Path is the namespace's name beneath its warehouse, one segment per level (["raw", "audio"]). The namespace need not
	// exist yet: it is locked once it is made.
	// +kubebuilder:validation:MinItems=1
	// +kubebuilder:validation:items:MinLength=1
	// +kubebuilder:validation:items:Pattern=`^[^$]+$`
	Path []string `json:"path"`
}

// Clearance is a principal the lock lets in. It gives no right of its own: whoever holds one still needs a grant.
type Clearance struct {
	// Principal is who is let in, as the catalog names them (dex~alice, or a machine identity such as
	// kubernetes~system:serviceaccount:<namespace>:<name>). Never a role.
	// +kubebuilder:validation:Pattern=`^[a-z0-9-]+~.+$`
	Principal string `json:"principal"`

	// Until is when the clearance ends. Without it the clearance has no end. One that has ended may stay in the resource,
	// and lets nobody in.
	// +optional
	Until *metav1.Time `json:"until,omitempty"`
}

// LakehouseLockSpec is the desired state of a lock.
type LakehouseLockSpec struct {
	// ProjectRef names the project the lock belongs to, by its id in the catalog. Fixed once the resource exists.
	// +kubebuilder:validation:XValidation:rule="self == oldSelf",message="projectRef is fixed after creation"
	ProjectRef CatalogProjectReference `json:"projectRef"`

	// Name is the lock's name, unique among the project's labels and fixed once the resource exists. Names under `sjobod`
	// are the platform's.
	// +kubebuilder:validation:MaxLength=255
	// +kubebuilder:validation:Pattern=`^[a-z0-9][a-z0-9_-]{0,62}(\.[a-z0-9][a-z0-9_-]{0,62}){0,3}$`
	// +kubebuilder:validation:XValidation:rule="self != 'sjobod' && !self.startsWith('sjobod.')",message="names under sjobod are the platform's"
	// +kubebuilder:validation:XValidation:rule="self == oldSelf",message="name is fixed after creation"
	Name string `json:"name"`

	// Description says what the lock is for.
	// +optional
	// +kubebuilder:validation:MaxLength=1024
	Description *string `json:"description,omitempty"`

	// Managers are the principals who may place the project's locks and decide whom they let in, never a role. They manage
	// every lock of the project. One removed here stays as long as another LakehouseLock of the project names them, and one
	// the estate's administrator appointed stays.
	// +kubebuilder:validation:MinItems=1
	// +listType=set
	// +kubebuilder:validation:items:Pattern=`^[a-z0-9-]+~.+$`
	Managers []string `json:"managers"`

	// Places are the namespaces the lock lies on. One removed here is unlocked only once every other one is locked.
	// +kubebuilder:validation:MinItems=1
	// +listType=atomic
	Places []LockedPlace `json:"places"`

	// Cleared are the principals the lock lets in. A clearance a lock manager gave stays.
	// +optional
	// +listType=map
	// +listMapKey=principal
	Cleared []Clearance `json:"cleared,omitempty"`

	// Upkeep are the machine accounts that may get credentials for the locked files, to tend them. One a lock manager named
	// stays.
	// +optional
	// +listType=set
	// +kubebuilder:validation:items:Pattern=`^(kubernetes|[a-z0-9-]*-client)~.+$`
	Upkeep []string `json:"upkeep,omitempty"`

	// Adopt takes over a lock of the name that already exists in the project. Without it such a lock is a conflict, and
	// nothing about it changes.
	// +optional
	Adopt bool `json:"adopt,omitempty"`
}

// PlaceStatus is one declared place as the catalog holds it.
type PlaceStatus struct {
	// Namespace is the place's name in the catalog, its warehouse and path joined by $.
	Namespace string `json:"namespace"`
	// State is locking, locked or unlocking.
	State string `json:"state"`
	// Exists says whether the catalog holds a namespace of that name. False is either one not made yet or a misspelled
	// name. Absent where the catalog could not tell.
	// +optional
	Exists *bool `json:"exists,omitempty"`
}

// LakehouseLockStatus is the observed state of the lock.
type LakehouseLockStatus struct {
	DeclarationStatus `json:",inline"`

	// Managers are the lock managers this resource has appointed, or is about to. One git no longer names is removed only
	// where it is among them.
	// +optional
	// +listType=set
	Managers []string `json:"managers,omitempty"`

	// Places are the declared places the lock lies on.
	// +optional
	// +listType=map
	// +listMapKey=namespace
	Places []PlaceStatus `json:"places,omitempty"`
}

// LakehouseLock declares a lock of a project in the lakehouse's catalog: where it lies, who manages it and whom it lets
// in. While the resource exists, the catalog refuses a change to what it declares from anyone but the operator. Deleting
// it unlocks nothing: the lock, its managers and its clearances stay, editable through the catalog's API.
//
// Whoever may edit one can let themselves in, so the operator takes it only from the namespaces its `lockNamespaces`
// value lists.
//
// +kubebuilder:object:root=true
// +kubebuilder:subresource:status
// +kubebuilder:resource:categories=lakehouse
// +kubebuilder:metadata:annotations="helm.sh/resource-policy=keep"
// +kubebuilder:printcolumn:name="Lock",type=string,JSONPath=`.spec.name`
// +kubebuilder:printcolumn:name="Project",type=string,JSONPath=`.spec.projectRef.id`
// +kubebuilder:printcolumn:name="Ready",type=string,JSONPath=`.status.conditions[?(@.type=="Ready")].status`
// +kubebuilder:printcolumn:name="Age",type=date,JSONPath=`.metadata.creationTimestamp`
type LakehouseLock struct {
	metav1.TypeMeta `json:",inline"`
	// +optional
	metav1.ObjectMeta `json:"metadata,omitempty"`

	Spec LakehouseLockSpec `json:"spec"`
	// +optional
	Status LakehouseLockStatus `json:"status,omitempty"`
}

// LakehouseLockList is a list of LakehouseLock.
//
// +kubebuilder:object:root=true
type LakehouseLockList struct {
	metav1.TypeMeta `json:",inline"`
	// +optional
	metav1.ListMeta `json:"metadata,omitempty"`

	Items []LakehouseLock `json:"items"`
}

// Declared is the status the operator writes on the resource.
func (l *LakehouseLock) Declared() *DeclarationStatus { return &l.Status.DeclarationStatus }
