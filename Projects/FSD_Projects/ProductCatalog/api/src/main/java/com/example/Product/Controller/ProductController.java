package com.example.Product.Controller;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.CrossOrigin;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import com.example.Product.Entity.Product;
import com.example.Product.Repo.ProductRepo;

@RestController
@CrossOrigin("*")
public class ProductController {

	@Autowired
	public ProductRepo pdt;
	
	@PostMapping("/Addproduct")
	public ResponseEntity<?> addProduct(@RequestBody Product product){
		pdt.save(product);
		return new ResponseEntity<>("Product Added Successfully",HttpStatus.OK);	
	}
	
	@GetMapping("/Getproduct")
	public ResponseEntity<?> getProduct(){
		var products=pdt.findAll();
		return new ResponseEntity<>(products,HttpStatus.OK);
		
	}
	
	@PutMapping("/UpdateProduct/{id}")
	public ResponseEntity<?> updateProduct(@RequestBody Product product,@PathVariable int id){
		var exProduct=pdt.findById(id).orElseThrow(() ->new RuntimeException("Product id not found"));
		exProduct.setPname(product.getPname());
		exProduct.setPqty(product.getPqty());
		exProduct.setPprice(product.getPprice());
		pdt.save(exProduct);
		return new ResponseEntity<>("Product Updated Successfully",HttpStatus.OK);
	}
	
	@DeleteMapping("/DeleteProduct/{id}")
	public ResponseEntity<?> deleteProduct(@PathVariable int id){
		var products1=pdt.findById(id).orElseThrow(() ->new RuntimeException("Product id not found"));
		pdt.delete(products1);
		return new ResponseEntity<>("Product Deleted Successfully",HttpStatus.OK);
		
	}
	
}