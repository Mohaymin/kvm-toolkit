import argparse
import sys
import libvirt
import uuid
import os
import json
from typing import List, Dict

KVM_URI = 'qemu:///system'

def connect_to_kvm():
    """Establishes connection to the KVM hypervisor."""
    try:
        conn = libvirt.open(KVM_URI)
        if conn is None:
            raise Exception(f'Failed to open connection to {KVM_URI}')
        return conn
    except libvirt.libvirtError as e:
        print(f"Error connecting to KVM: {e}")
        sys.exit(1)


def migrate_vm(vm_name, dest_uri):
    """
    Migrates a running VM from the local host to a destination host.
    
    Args:
        vm_name: Name of the VM to migrate.
        dest_uri: The libvirt connection URI of the destination host 
                  (e.g., 'qemu+ssh://user@dest_hostname/system').
    """
    conn = connect_to_kvm()
    try:
        vm_domain = conn.lookupByName(vm_name)
        
        # Flags for live migration (LIBVIRT_MIGRATE_LIVE) and 
        # allowing non-shared storage (LIBVIRT_MIGRATE_UNDEFINE_SOURCE)
        flags = libvirt.VIR_MIGRATE_LIVE | libvirt.VIR_MIGRATE_UNDEFINE_SOURCE
        
        print(f"Attempting live migration of '{vm_name}' to '{dest_uri}'...")
        
        # Initiate migration
        vm_domain.migrate(
            dest_uri,  # Destination URI
            flags,     # Migration flags
            None,      # Name of the destination domain (None means same name)
            None,      # Bandwidth limit (optional)
            0          # Timeout (0 means indefinite)
        )
        print(f"✅ Migration of '{vm_name}' initiated successfully.")

    except libvirt.libvirtError as e:
        print(f"Error during VM migration: {e}")
    finally:
        conn.close()
    # Example Call (Requires SSH access and libvirtd running on the destination)
    # migrate_vm("my_vm_name", "qemu+ssh://root@192.168.1.100/system")


def clone_vm(source_vm_name, new_vm_name, new_disk_path):
    """
    Clones the configuration of a source VM to a new VM.
    
    Args:
        source_vm_name: Name of the VM to clone.
        new_vm_name: Name for the new cloned VM.
        new_disk_path: Full path to the *NEW* disk image file for the clone.
    """
    conn = connect_to_kvm()
    try:
        source_domain = conn.lookupByName(source_vm_name)
        source_xml = source_domain.XMLDesc(0)
        
        # Modify the XML for the new VM
        new_uuid = str(uuid.uuid4())
        new_mac = '52:54:00:%02x:%02x:%02x' % (
            os.urandom(1)[0], os.urandom(1)[0], os.urandom(1)[0])

        cloned_xml = source_xml.replace(source_vm_name, new_vm_name)
        cloned_xml = cloned_xml.replace(source_domain.UUIDString(), new_uuid)
        
        # Replace disk source file path (Crude XML modification, better done with an XML parser)
        # This is a basic example; a robust solution uses `xml.etree.ElementTree`
        cloned_xml = cloned_xml.replace(
            source_domain.XMLDesc(0).split('<source file=\'')[1].split('\'/>')[0], 
            new_disk_path
        )
        
        # Remove the old MAC address to allow libvirt to generate a new one
        cloned_xml = cloned_xml.replace(source_domain.XMLDesc(0).split('<mac address=\'')[1].split('\'/>')[0], new_mac)

        # Define the new domain
        conn.defineXML(cloned_xml)
        print(f"VM '{source_vm_name}' cloned successfully as '{new_vm_name}'.")

    except libvirt.libvirtError as e:
        print(f"Error during VM cloning: {e}")
    finally:
        conn.close()

    # Example Call (Requires copying the disk image first!)
    # clone_vm("original_server", "new_cloned_server", "/var/lib/libvirt/images/new_cloned_server.qcow2")


def auto_create_vms(template_file):
    print(f"Executing auto-creation from template: '{template_file}'")
    auto_create_vms(template_file)

# --- Template Specification File (VM_SPECS.json) ---
# [
#     {
#         "name": "web-server-01",
#         "memory_mb": 2048,
#         "vcpus": 2,
#         "disk_path": "/var/lib/libvirt/images/web-server-01.qcow2"
#     },
#     {
#         "name": "db-server-01",
#         "memory_mb": 4096,
#         "vcpus": 4,
#         "disk_path": "/var/lib/libvirt/images/db-server-01.qcow2"
#     }
# ]
def _generate_xml(spec: Dict):
    # Generates a basic libvirt XML based on the specification
    
    xml_template = f"""
<domain type='kvm'>
  <name>{spec['name']}</name>
  <uuid>{uuid.uuid4()}</uuid>
  <memory unit='KiB'>{spec['memory_mb'] * 1024}</memory>
  <currentMemory unit='KiB'>{spec['memory_mb'] * 1024}</currentMemory>
  <vcpu placement='static'>{spec['vcpus']}</vcpu>
  <os>
    <type arch='x86_64' machine='pc-i440fx-7.0'>hvm</type>
  </os>
  <devices>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2'/>
      <source file='{spec['disk_path']}'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <interface type='network'>
      <source network='default'/>
      <model type='virtio'/>
    </interface>
  </devices>
</domain>
"""
    return xml_template.strip()

def auto_create_vms(template_file: str):
    """
    Reads a specification file and automatically creates a collection of VMs.
    
    Args:
        template_file: Path to the JSON specification file.
    """
    conn = connect_to_kvm()
    
    try:
        with open(template_file, 'r') as f:
            vm_specs: List[Dict] = json.load(f)

        for spec in vm_specs:
            vm_name = spec['name']
            print(f"Processing VM: {vm_name}...")
            
            # Check if VM already exists
            try:
                conn.lookupByName(vm_name)
                print(f"VM '{vm_name}' already exists. Skipping.")
                continue
            except libvirt.libvirtError:
                pass # VM not found, proceed to create
            
            # Generate XML and define the domain
            vm_xml = _generate_xml(spec)
            conn.defineXML(vm_xml)
            
            # Optional: Start the VM immediately
            new_domain = conn.lookupByName(vm_name)
            new_domain.create()
            
            print(f"Successfully created and started VM: {vm_name}")

    except FileNotFoundError:
        print(f"Error: Template file not found at {template_file}")
    except json.JSONDecodeError:
        print(f"Error: Invalid JSON format in {template_file}")
    except libvirt.libvirtError as e:
        print(f"libvirt Error: {e}")
    finally:
        conn.close()

# Example Call (Ensure VM_SPECS.json and the disk images are already created)
# auto_create_vms("VM_SPECS.json")

################################################################################
##################### Code for CLI #############################################
################################################################################

def main():
    # Main function to parse command-line arguments
    parser = argparse.ArgumentParser(
        description="A Python CLI toolkit for KVM/libvirt management.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    
    # Create the subparser to handle different commands (migrate, clone, autocreate)
    subparsers = parser.add_subparsers(
        dest='command',
        required=True,
        help='Available commands'
    )

    # 1. MIGRATE Command
    parser_migrate = subparsers.add_parser(
        'migrate',
        help='Migrate a VM from the current host to a destination host.'
    )
    parser_migrate.add_argument(
        '--vm',
        required=True,
        help='Name of the VM to migrate.'
    )
    parser_migrate.add_argument(
        '--dest',
        required=True,
        help="Destination libvirt URI (e.g., 'qemu+ssh://user@remote/system')."
    )
    parser_migrate.set_defaults(func=handle_migrate)

    # 2. CLONE Command
    parser_clone = subparsers.add_parser(
        'clone',
        help='Clone an existing VM configuration and storage.'
    )
    parser_clone.add_argument(
        '--source',
        required=True,
        help='Name of the source VM to clone.'
    )
    parser_clone.add_argument(
        '--new-name',
        required=True,
        help='New name for the cloned VM.'
    )
    parser_clone.add_argument(
        '--new-disk-path',
        required=True,
        help='Full path for the new disk image file (e.g., /var/lib/libvirt/images/new.qcow2).'
    )
    parser_clone.set_defaults(func=handle_clone)

    # 3. AUTOCREATE Command
    parser_autocreate = subparsers.add_parser(
        'autocreate',
        help='Automatically create multiple VMs from a specification template file.'
    )
    parser_autocreate.add_argument(
        '--template-file',
        required=True,
        help='Path to the JSON/YAML file containing VM specifications.'
    )
    parser_autocreate.set_defaults(func=handle_autocreate)

    # Parse and execute
    args = parser.parse_args()
    args.func(args)


def handle_migrate(args):
    # Handler function for the 'migrate' command.
    migrate_vm(args.vm, args.dest)


def handle_clone(args):
    # Handler function for the 'clone' command.
    clone_vm(args.source, args.new_name, args.new_disk_path)


def handle_autocreate(args):
    # Handler function for the 'autocreate' command.
    auto_create_vms(args.template_file)


if __name__ == '__main__':
    main()